"""Casos de uso del lanzamiento a Meta.

- LaunchService (API): valida, arma una FOTO INSTANTÁNEA de los anuncios (imagen, destino,
  textos por canal) y la guarda en el evento CampaignLaunchRequested (202). Así el worker
  publica exactamente lo que el usuario vio en la vista previa.
- LaunchCampaignHandler (worker): por canal crea campaña → ad set (público real) → por cada
  variante de texto un creativo + un anuncio, todo en PAUSED. Idempotente: guarda cada id de
  Meta apenas se crea y en un reintento continúa donde quedó.
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.core.config import Settings
from app.core.errors import BusinessRuleError, InvalidStateError, NotFoundError
from app.modules.ai.repository import AiRepository
from app.modules.creatives.repository import CreativeRepository
from app.modules.creatives.service import anuncios_desde_propuesta, whatsapp_link
from app.modules.meta.graph import MetaAdsPort, MetaApiError
from app.modules.meta.mapping import (
    build_ad_params,
    build_adset_params,
    build_campaign_params,
    build_creative_params,
)
from app.modules.meta.repository import MetaCampaign, MetaCampaignRepository
from app.modules.organizations.deps import OrgContext
from app.modules.plans.repository import PlanRepository
from app.shared.events import (
    CAMPAIGN_LAUNCH_REQUESTED,
    DomainEvent,
    EventDispatcher,
    EventRepository,
    publish_after_commit,
)
from app.shared.types import CANAL_LEGADO, utcnow

LAUNCHABLE_STATES = frozenset({"OPTIMIZADO", "LISTO"})


class LaunchService:
    def __init__(
        self,
        plans: PlanRepository,
        events: EventRepository,
        dispatcher: EventDispatcher,
        settings: Settings,
        creatives: CreativeRepository | None = None,
        ai: AiRepository | None = None,
    ) -> None:
        self._plans = plans
        self._events = events
        self._dispatcher = dispatcher
        self._settings = settings
        self._creatives = creatives
        self._ai = ai

    async def _paquete(self, ctx: OrgContext, plan_id: UUID, canales: list[str]) -> dict[str, Any]:
        """Imagen + destino + anuncios por canal; 422 si falta algo para publicar."""
        if self._creatives is None or self._ai is None:
            return {}
        c = await self._creatives.get(ctx.org_id, plan_id)
        if c is None or not c.image_hash:
            raise BusinessRuleError(
                "NO_CREATIVE", "Sube una foto para los anuncios antes de lanzar"
            )
        link = (
            c.destino_url
            if c.destino_tipo in ("WEB", "LANDING")
            else whatsapp_link(ctx.organization.whatsapp_number)
        )
        if not link:
            raise BusinessRuleError("NO_DESTINATION", "Define el destino (WhatsApp o web)")
        prop = await self._ai.latest_applied(ctx.org_id, plan_id) or await self._ai.latest_proposal(
            ctx.org_id, plan_id
        )
        return {
            "creativo": {"image_hash": c.image_hash, "link": link},
            "anuncios": [
                a.__dict__ for a in anuncios_desde_propuesta(prop.output if prop else None, canales)
            ],
        }

    async def request_launch(self, ctx: OrgContext, plan_id: UUID) -> DomainEvent:
        if not self._settings.meta_configured:
            raise BusinessRuleError(
                "META_NOT_CONFIGURED", "La integración con Meta no está configurada"
            )
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        if plan.es_demo:
            raise InvalidStateError("La campaña de demostración es simulada: no se publica en Meta")
        canales = [c for c in plan.channels if c.tipo_canal != CANAL_LEGADO]
        if not canales:
            raise BusinessRuleError(
                "NO_CHANNELS",
                "El plan no tiene canales de Facebook o Instagram (WhatsApp ya no es un canal)",
            )
        if plan.estado not in LAUNCHABLE_STATES:
            raise InvalidStateError(
                f"El plan está en {plan.estado}; optimiza el presupuesto antes de lanzarlo"
            )
        paquete = await self._paquete(ctx, plan.id, [c.tipo_canal for c in canales])
        event = DomainEvent(
            organization_id=ctx.org_id,
            aggregate_id=plan.id,
            type=CAMPAIGN_LAUNCH_REQUESTED,
            payload={"plan_id": str(plan.id), "requested_by": ctx.user.id, **paquete},
        )
        await self._events.add(event)  # 409 si ya hay un lanzamiento en curso
        await self._events.commit()
        await publish_after_commit(self._events, self._dispatcher, event)
        return event


@dataclass
class LaunchOutcome:
    errors: list[str] = field(default_factory=list)
    transient: bool = False

    @property
    def ok(self) -> bool:
        return not self.errors


class LaunchCampaignHandler:
    def __init__(
        self,
        plans: PlanRepository,
        metas: MetaCampaignRepository,
        ads: MetaAdsPort,
        settings: Settings,
        publico: dict[str, Any] | None = None,
    ) -> None:
        self._plans = plans
        self._metas = metas
        self._ads = ads
        self._s = settings
        self._publico = publico  # público de la propuesta aplicada (claves de Meta)

    async def _persist(self, row: MetaCampaign) -> None:
        await self._metas.save(row)
        await self._metas.commit()

    async def handle(self, event: DomainEvent) -> LaunchOutcome:
        outcome = LaunchOutcome()
        plan = await self._plans.get(event.organization_id, event.aggregate_id)
        if plan is None:  # borrado entre la solicitud y el proceso: nada que hacer
            return outcome
        account, page = self._s.meta_ad_account_id, self._s.meta_page_id
        creativo = event.payload.get("creativo")
        anuncios = event.payload.get("anuncios") or []
        existing = {r.channel_id: r for r in await self._metas.list_for_plan(plan.id)}
        now = utcnow()

        for ch in plan.channels:
            if ch.tipo_canal == CANAL_LEGADO:
                continue  # canal antiguo: ya no se crean campañas de WhatsApp
            row = existing.get(ch.id) or MetaCampaign(plan_id=plan.id, channel_id=ch.id)
            variantes = (
                [a for a in anuncios if a["tipo_canal"] == ch.tipo_canal] if creativo else []
            )
            hechos = {a["variante"] for a in row.meta_ads if a.get("ad_id")}
            if (
                row.status == "PAUSED"
                and row.meta_adset_id
                and all(v["variante"] in hechos for v in variantes)
            ):
                continue  # ya creado completo en un intento anterior
            try:
                if not row.meta_campaign_id:
                    row.meta_campaign_id = await self._ads.create_campaign(
                        account, build_campaign_params(plan, ch)
                    )
                    await self._persist(row)  # persistir el id antes del siguiente paso
                if self._s.meta_validate_only:
                    row.status, row.last_error = "DRAFT", None  # validado, nada creado
                else:
                    if not row.meta_adset_id:
                        row.meta_adset_id = await self._ads.create_adset(
                            account,
                            build_adset_params(
                                plan,
                                ch,
                                row.meta_campaign_id or "",
                                page_id=page,
                                country=self._s.meta_country,
                                now=now,
                                publico=self._publico,
                            ),
                        )
                        await self._persist(row)
                    for v in variantes:
                        if v["variante"] in hechos:
                            continue
                        entry = next(
                            (a for a in row.meta_ads if a["variante"] == v["variante"]), None
                        )
                        if entry is None:
                            entry = {"variante": v["variante"], "creative_id": None, "ad_id": None}
                            row.meta_ads.append(entry)
                        if not entry["creative_id"]:
                            entry["creative_id"] = await self._ads.create_adcreative(
                                account,
                                build_creative_params(
                                    plan,
                                    ch,
                                    v,
                                    page_id=page,
                                    image_hash=creativo["image_hash"],
                                    link=creativo["link"],
                                ),
                            )
                            await self._persist(row)
                        entry["ad_id"] = await self._ads.create_ad(
                            account,
                            build_ad_params(
                                plan,
                                ch,
                                v["variante"],
                                row.meta_adset_id or "",
                                entry["creative_id"],
                            ),
                        )
                        await self._persist(row)
                    row.status, row.last_error = "PAUSED", None
            except MetaApiError as exc:
                row.status, row.last_error = "ERROR", exc.describe()
                outcome.errors.append(f"{ch.tipo_canal}: {exc.describe()}")
                outcome.transient = outcome.transient or exc.transient
            await self._persist(row)

        if outcome.ok and not self._s.meta_validate_only:
            plan.estado = "LANZADO"
            plan.updated_at = utcnow()
            await self._plans.update(plan)
            await self._plans.commit()
        return outcome
