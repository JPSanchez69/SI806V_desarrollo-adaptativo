"""Casos de uso del lanzamiento a Meta.

- LaunchService (API): valida y registra el evento CampaignLaunchRequested (202).
- LaunchCampaignHandler (worker): crea campaña + ad set por canal en PAUSED. Idempotente:
  guarda cada id de Meta apenas se crea y en un reintento continúa donde quedó.
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.core.config import Settings
from app.core.errors import BusinessRuleError, InvalidStateError, NotFoundError
from app.modules.meta.graph import MetaAdsPort, MetaApiError
from app.modules.meta.mapping import build_adset_params, build_campaign_params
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
from app.shared.types import utcnow

LAUNCHABLE_STATES = frozenset({"OPTIMIZADO", "LISTO"})


class LaunchService:
    def __init__(
        self,
        plans: PlanRepository,
        events: EventRepository,
        dispatcher: EventDispatcher,
        settings: Settings,
    ) -> None:
        self._plans = plans
        self._events = events
        self._dispatcher = dispatcher
        self._settings = settings

    async def request_launch(self, ctx: OrgContext, plan_id: UUID) -> DomainEvent:
        if not self._settings.meta_configured:
            raise BusinessRuleError(
                "META_NOT_CONFIGURED", "La integración con Meta no está configurada"
            )
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        if not plan.channels:
            raise BusinessRuleError("NO_CHANNELS", "El plan no tiene canales configurados")
        if plan.estado not in LAUNCHABLE_STATES:
            raise InvalidStateError(
                f"El plan está en {plan.estado}; optimiza el presupuesto antes de lanzarlo"
            )
        event = DomainEvent(
            organization_id=ctx.org_id,
            aggregate_id=plan.id,
            type=CAMPAIGN_LAUNCH_REQUESTED,
            payload={"plan_id": str(plan.id), "requested_by": ctx.user.id},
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

    async def handle(self, event: DomainEvent) -> LaunchOutcome:
        outcome = LaunchOutcome()
        plan = await self._plans.get(event.organization_id, event.aggregate_id)
        if plan is None:  # borrado entre la solicitud y el proceso: nada que hacer
            return outcome
        account = self._s.meta_ad_account_id
        existing = {r.channel_id: r for r in await self._metas.list_for_plan(plan.id)}
        now = utcnow()

        for ch in plan.channels:
            row = existing.get(ch.id) or MetaCampaign(plan_id=plan.id, channel_id=ch.id)
            if row.status == "PAUSED" and row.meta_adset_id:
                continue  # ya creado en un intento anterior
            try:
                if not row.meta_campaign_id:
                    row.meta_campaign_id = await self._ads.create_campaign(
                        account, build_campaign_params(plan, ch)
                    )
                    await self._metas.save(row)  # persistir el id antes del siguiente paso
                    await self._metas.commit()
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
                                page_id=self._s.meta_page_id,
                                country=self._s.meta_country,
                                now=now,
                                publico=self._publico,
                            ),
                        )
                    row.status, row.last_error = "PAUSED", None
            except MetaApiError as exc:
                row.status, row.last_error = "ERROR", exc.describe()
                outcome.errors.append(f"{ch.tipo_canal}: {exc.describe()}")
                outcome.transient = outcome.transient or exc.transient
            await self._metas.save(row)
            await self._metas.commit()

        if outcome.ok and not self._s.meta_validate_only:
            plan.estado = "LANZADO"
            plan.updated_at = utcnow()
            await self._plans.update(plan)
            await self._plans.commit()
        return outcome
