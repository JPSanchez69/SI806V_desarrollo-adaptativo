"""Activar / pausar las campañas de un plan en Meta.

- CampaignStatusService (API): valida el estado del plan y, al ACTIVAR, exige que el usuario
  confirme el gasto máximo (calculado aquí, no enviado por la app) → evento en el outbox.
- CampaignStatusHandler (worker): al activar pone primero el `spend_cap` de cada campaña y
  luego activa anuncios → conjunto → campaña (la campaña al final, para que nada se entregue
  a medio configurar). Al pausar, el orden inverso (la campaña primero corta la entrega).
  Es idempotente: repetir el evento deja el mismo estado.
"""

import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.config import Settings
from app.core.errors import BusinessRuleError, InvalidStateError, NotFoundError
from app.modules.meta.graph import MetaApiError, MetaStatusPort
from app.modules.meta.mapping import to_minor_units
from app.modules.meta.repository import MetaCampaign, MetaCampaignRepository
from app.modules.organizations.deps import OrgContext
from app.modules.plans.domain import Channel, Plan
from app.modules.plans.repository import PlanRepository
from app.shared.events import (
    CAMPAIGN_STATUS_REQUESTED,
    DomainEvent,
    EventDispatcher,
    EventRepository,
    publish_after_commit,
)
from app.shared.types import utcnow

log = logging.getLogger("adaptads.meta.status")

ACTIVAR, PAUSAR = "ACTIVAR", "PAUSAR"
ACTIVABLE = frozenset({"LANZADO", "PAUSADO"})
PAUSABLE = frozenset({"ACTIVO"})


def dias_plan(plan: Plan, hoy: date | None = None) -> int:
    """Días que aún puede entregar la campaña (desde hoy o el inicio hasta el fin)."""
    desde = max(plan.fecha_inicio, hoy or date.today())
    return max((plan.fecha_fin - desde).days + 1, 1)


def gasto_maximo_canal(plan: Plan, ch: Channel, hoy: date | None = None) -> Decimal:
    """Tope de gasto de un canal: diario × días restantes, o el total si es de por vida."""
    if ch.budget_type == "DAILY":
        return (ch.presupuesto_asignado * dias_plan(plan, hoy)).quantize(Decimal("0.01"))
    return ch.presupuesto_asignado.quantize(Decimal("0.01"))


def _con_anuncios(rows: list[MetaCampaign]) -> list[MetaCampaign]:
    return [r for r in rows if r.meta_campaign_id and any(a.get("ad_id") for a in r.meta_ads)]


class CampaignStatusService:
    def __init__(
        self,
        plans: PlanRepository,
        metas: MetaCampaignRepository,
        events: EventRepository,
        dispatcher: EventDispatcher,
        settings: Settings,
    ) -> None:
        self._plans = plans
        self._metas = metas
        self._events = events
        self._dispatcher = dispatcher
        self._settings = settings

    async def _contexto(self, ctx: OrgContext, plan_id: UUID) -> tuple[Plan, list[MetaCampaign]]:
        if not self._settings.meta_configured:
            raise BusinessRuleError(
                "META_NOT_CONFIGURED", "La integración con Meta no está configurada"
            )
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        if getattr(plan, "es_demo", False):
            raise InvalidStateError("La campaña de demostración es simulada: no se publica")
        rows = _con_anuncios(await self._metas.list_for_plan(plan.id))
        if not rows:
            raise BusinessRuleError(
                "NOTHING_TO_ACTIVATE", "El plan no tiene anuncios creados en Meta; lánzalo primero"
            )
        return plan, rows

    async def resumen(self, ctx: OrgContext, plan_id: UUID) -> dict[str, Any]:
        """Lo que la app muestra antes de confirmar: gasto máximo por canal y total."""
        plan, rows = await self._contexto(ctx, plan_id)
        canales = {c.id: c for c in plan.channels}
        detalle = [
            {
                "tipo_canal": canales[r.channel_id].tipo_canal,
                "gasto_maximo": gasto_maximo_canal(plan, canales[r.channel_id]),
            }
            for r in rows
            if r.channel_id in canales
        ]
        return {
            "plan_estado": plan.estado,
            "moneda": plan.moneda,
            "canales": detalle,
            "gasto_maximo": sum((d["gasto_maximo"] for d in detalle), Decimal("0")),
            "dias": dias_plan(plan),
        }

    async def request(
        self, ctx: OrgContext, plan_id: UUID, accion: str, confirmar_monto: Decimal | None = None
    ) -> DomainEvent:
        plan, rows = await self._contexto(ctx, plan_id)
        caps: dict[str, int] = {}
        if accion == ACTIVAR:
            if plan.estado not in ACTIVABLE:
                raise InvalidStateError(
                    f"El plan está en {plan.estado}; lánzalo antes de activarlo"
                )
            res = await self.resumen(ctx, plan_id)
            if (
                confirmar_monto is None
                or Decimal(confirmar_monto).quantize(Decimal("0.01")) != res["gasto_maximo"]
            ):
                raise BusinessRuleError(
                    "SPEND_NOT_CONFIRMED",
                    f"Confirma el gasto máximo de {plan.moneda} {res['gasto_maximo']} para activar",
                )
            canales = {c.id: c for c in plan.channels}
            caps = {
                str(r.channel_id): to_minor_units(gasto_maximo_canal(plan, canales[r.channel_id]))
                for r in rows
                if r.channel_id in canales
            }
        elif plan.estado not in PAUSABLE:
            raise InvalidStateError(f"El plan está en {plan.estado}; solo se pausa si está activo")

        event = DomainEvent(
            organization_id=ctx.org_id,
            aggregate_id=plan.id,
            type=CAMPAIGN_STATUS_REQUESTED,
            payload={
                "plan_id": str(plan.id),
                "accion": accion,
                "spend_caps": caps,
                "requested_by": ctx.user.id,
                "monto_confirmado": str(confirmar_monto) if confirmar_monto is not None else None,
            },
        )
        await self._events.add(event)  # 409 si ya hay un cambio de estado en curso
        await self._events.commit()
        await publish_after_commit(self._events, self._dispatcher, event)
        return event


@dataclass
class StatusOutcome:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    transient: bool = False

    @property
    def ok(self) -> bool:
        return not self.errors


class CampaignStatusHandler:
    def __init__(
        self, plans: PlanRepository, metas: MetaCampaignRepository, ads: MetaStatusPort
    ) -> None:
        self._plans = plans
        self._metas = metas
        self._ads = ads

    async def handle(self, event: DomainEvent) -> StatusOutcome:
        out = StatusOutcome()
        plan = await self._plans.get(event.organization_id, event.aggregate_id)
        if plan is None:
            return out
        accion = event.payload.get("accion")
        caps: dict[str, int] = event.payload.get("spend_caps") or {}
        activar = accion == ACTIVAR
        meta_status = "ACTIVE" if activar else "PAUSED"

        for row in _con_anuncios(await self._metas.list_for_plan(plan.id)):
            ads = [a["ad_id"] for a in row.meta_ads if a.get("ad_id")]
            try:
                if activar:
                    cap = caps.get(str(row.channel_id))
                    if cap:
                        try:
                            await self._ads.set_spend_cap(row.meta_campaign_id or "", cap)
                        except MetaApiError as exc:
                            if exc.transient:
                                raise
                            # Meta exige un mínimo para spend_cap: el gasto sigue acotado por
                            # el presupuesto del conjunto de anuncios y su fecha de fin.
                            out.warnings.append(f"spend_cap: {exc.describe()}")
                            log.warning("spend_cap rechazado en %s: %s", row.meta_campaign_id, exc)
                    orden = [*ads, row.meta_adset_id, row.meta_campaign_id]
                else:
                    orden = [row.meta_campaign_id, row.meta_adset_id, *ads]
                for obj in orden:
                    if obj:
                        await self._ads.update_status(obj, meta_status)
                row.status, row.last_error = meta_status, None
            except MetaApiError as exc:
                row.last_error = exc.describe()
                out.errors.append(exc.describe())
                out.transient = out.transient or exc.transient
            await self._metas.save(row)
            await self._metas.commit()

        if out.ok:
            plan.estado = "ACTIVO" if activar else "PAUSADO"
            plan.updated_at = utcnow()
            await self._plans.update(plan)
            await self._plans.commit()
        return out
