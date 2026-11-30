from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_session
from app.core.errors import NotFoundError
from app.modules.ai.repository import AiRepository
from app.modules.ai.router import get_ai_repository
from app.modules.creatives.repository import CreativeRepository
from app.modules.creatives.router import get_creative_repository
from app.modules.meta.graph import MetaGraphClient
from app.modules.meta.launch import LaunchService
from app.modules.meta.repository import MetaCampaignRepository, SqlMetaCampaignRepository
from app.modules.meta.status import ACTIVAR, PAUSAR, CampaignStatusService
from app.modules.meta.structure import CampaignStructureService, MetaStatusReadPort
from app.modules.organizations.deps import OrgContext, get_org_context, get_writable_org_context
from app.modules.plans.repository import PlanRepository
from app.modules.plans.router import get_plan_repository
from app.shared.events import (
    CAMPAIGN_LAUNCH_REQUESTED,
    CAMPAIGN_STATUS_REQUESTED,
    CloudTasksDispatcher,
    DomainEvent,
    EventDispatcher,
    EventRepository,
    NullDispatcher,
    SqlEventRepository,
)

router = APIRouter(prefix="/planes", tags=["meta"])


def get_event_repository(session: AsyncSession = Depends(get_session)) -> EventRepository:
    return SqlEventRepository(session)


def get_meta_campaign_repository(
    session: AsyncSession = Depends(get_session),
) -> MetaCampaignRepository:
    return SqlMetaCampaignRepository(session)


def get_event_dispatcher(settings: Settings = Depends(get_settings)) -> EventDispatcher:
    return CloudTasksDispatcher(settings) if settings.tasks_configured else NullDispatcher()


class LaunchOut(BaseModel):
    evento_id: UUID
    estado: str
    mensaje: str


class MetaCampaignOut(BaseModel):
    tipo_canal: str
    estado: str
    meta_campaign_id: str | None
    meta_adset_id: str | None
    anuncios: int = 0  # anuncios creados en Meta (variantes de texto)
    error: str | None


class LaunchStatusOut(BaseModel):
    estado: str
    intentos: int
    error: str | None
    creado: datetime


class MetaStatusOut(BaseModel):
    plan_estado: str
    lanzamiento: LaunchStatusOut | None
    cambio_estado: LaunchStatusOut | None = None  # último activar/pausar
    campanas: list[MetaCampaignOut]


@router.post(
    "/{plan_id}/lanzar",
    response_model=LaunchOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Crear la estructura en Meta (campaña + ad set por canal, en PAUSA) — asíncrono",
    responses={
        404: {"description": "Plan inexistente"},
        409: {"description": "Plan no optimizado o lanzamiento en curso"},
        422: {"description": "Sin canales o Meta no configurado"},
    },
)
async def launch_plan(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    plans: PlanRepository = Depends(get_plan_repository),
    events: EventRepository = Depends(get_event_repository),
    dispatcher: EventDispatcher = Depends(get_event_dispatcher),
    settings: Settings = Depends(get_settings),
    creatives: CreativeRepository = Depends(get_creative_repository),
    ai: AiRepository = Depends(get_ai_repository),
) -> LaunchOut:
    svc = LaunchService(plans, events, dispatcher, settings, creatives, ai)
    event = await svc.request_launch(ctx, plan_id)
    return LaunchOut(
        evento_id=event.id,
        estado=event.status,
        mensaje="Lanzamiento en proceso; consulta GET /planes/{id}/meta",
    )


class GastoCanalOut(BaseModel):
    tipo_canal: str
    gasto_maximo: Decimal


class ActivacionResumenOut(BaseModel):
    plan_estado: str
    moneda: str
    dias: int
    gasto_maximo: Decimal
    canales: list[GastoCanalOut]


class ActivarIn(BaseModel):
    confirmar_monto: Decimal = Field(
        ..., gt=0, description="Debe coincidir con el gasto máximo de GET /activacion"
    )


def _status_service(
    plans: PlanRepository = Depends(get_plan_repository),
    metas: MetaCampaignRepository = Depends(get_meta_campaign_repository),
    events: EventRepository = Depends(get_event_repository),
    dispatcher: EventDispatcher = Depends(get_event_dispatcher),
    settings: Settings = Depends(get_settings),
) -> CampaignStatusService:
    return CampaignStatusService(plans, metas, events, dispatcher, settings)


@router.get(
    "/{plan_id}/activacion",
    response_model=ActivacionResumenOut,
    summary="Gasto máximo que se confirmará al activar (por canal y total)",
)
async def activation_summary(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    svc: CampaignStatusService = Depends(_status_service),
) -> ActivacionResumenOut:
    return ActivacionResumenOut(**await svc.resumen(ctx, plan_id))


@router.post(
    "/{plan_id}/activar",
    response_model=LaunchOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Activar las campañas en Meta (gasta dinero real) — requiere confirmar el monto",
    responses={
        409: {"description": "Plan no lanzado o cambio en curso"},
        422: {"description": "Monto no confirmado o sin anuncios"},
    },
)
async def activate_plan(
    plan_id: UUID,
    body: ActivarIn,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: CampaignStatusService = Depends(_status_service),
) -> LaunchOut:
    ev = await svc.request(ctx, plan_id, ACTIVAR, body.confirmar_monto)
    return LaunchOut(evento_id=ev.id, estado=ev.status, mensaje="Activación en proceso")


@router.post(
    "/{plan_id}/pausar",
    response_model=LaunchOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Pausar las campañas en Meta",
)
async def pause_plan(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: CampaignStatusService = Depends(_status_service),
) -> LaunchOut:
    ev = await svc.request(ctx, plan_id, PAUSAR)
    return LaunchOut(evento_id=ev.id, estado=ev.status, mensaje="Pausa en proceso")


@router.get(
    "/{plan_id}/meta",
    response_model=MetaStatusOut,
    summary="Estado del lanzamiento y campañas creadas en Meta",
)
async def meta_status(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    plans: PlanRepository = Depends(get_plan_repository),
    metas: MetaCampaignRepository = Depends(get_meta_campaign_repository),
    events: EventRepository = Depends(get_event_repository),
) -> MetaStatusOut:
    plan = await plans.get(ctx.org_id, plan_id)
    if plan is None:
        raise NotFoundError()
    tipo = {c.id: c.tipo_canal for c in plan.channels}

    def _st(ev: DomainEvent | None) -> LaunchStatusOut | None:
        if ev is None:
            return None
        return LaunchStatusOut(
            estado=ev.status, intentos=ev.attempts, error=ev.last_error, creado=ev.created_at
        )

    return MetaStatusOut(
        plan_estado=plan.estado,
        lanzamiento=_st(await events.latest(plan.id, CAMPAIGN_LAUNCH_REQUESTED)),
        cambio_estado=_st(await events.latest(plan.id, CAMPAIGN_STATUS_REQUESTED)),
        campanas=[
            MetaCampaignOut(
                tipo_canal=tipo.get(r.channel_id, "?"),
                estado=r.status,
                meta_campaign_id=r.meta_campaign_id,
                meta_adset_id=r.meta_adset_id,
                anuncios=sum(1 for a in r.meta_ads if a.get("ad_id")),
                error=r.last_error,
            )
            for r in await metas.list_for_plan(plan.id)
        ],
    )


# ---------- Estructura de la campaña (revisión) ----------


def get_meta_reader(settings: Settings = Depends(get_settings)) -> MetaStatusReadPort | None:
    if not settings.meta_access_token:
        return None
    return MetaGraphClient(settings.meta_access_token, settings.meta_api_version)


@router.get(
    "/{plan_id}/estructura",
    summary="Campaña → conjunto de anuncios (público, ubicaciones, presupuesto) → anuncios",
)
async def campaign_structure(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    plans: PlanRepository = Depends(get_plan_repository),
    metas: MetaCampaignRepository = Depends(get_meta_campaign_repository),
    creatives: CreativeRepository = Depends(get_creative_repository),
    ai: AiRepository = Depends(get_ai_repository),
    settings: Settings = Depends(get_settings),
    reader: MetaStatusReadPort | None = Depends(get_meta_reader),
) -> dict[str, Any]:
    plan = await plans.get(ctx.org_id, plan_id)
    if plan is None:
        raise NotFoundError()
    svc = CampaignStructureService(
        metas,
        creatives,
        ai,
        page_id=settings.meta_page_id,
        ad_account=settings.meta_ad_account_id,
        country=settings.meta_country,
        reader=reader,
    )
    return await svc.build(ctx, plan)
