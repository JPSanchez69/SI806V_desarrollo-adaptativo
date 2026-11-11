from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_session
from app.core.errors import NotFoundError, ValidationAppError
from app.modules.agent.deps import get_agent_repository
from app.modules.agent.repository import AgentRepository
from app.modules.ai.llm import LlmPort, VertexGeminiClient
from app.modules.ai.proposal import Propuesta
from app.modules.ai.repository import AiProposal, AiRepository, SqlAiRepository
from app.modules.ai.service import ProposalService
from app.modules.meta.graph import MetaGraphClient, MetaSearchPort
from app.modules.organizations.deps import (
    OrgContext,
    get_org_context,
    get_org_repository,
    get_writable_org_context,
)
from app.modules.organizations.repository import OrganizationRepository
from app.modules.plans.repository import PlanRepository
from app.modules.plans.router import get_plan_repository
from app.modules.plans.schemas import PlanOut

router = APIRouter(tags=["asistente IA"])


def get_ai_repository(session: AsyncSession = Depends(get_session)) -> AiRepository:
    return SqlAiRepository(session)


def get_llm(settings: Settings = Depends(get_settings)) -> LlmPort | None:
    return VertexGeminiClient(settings) if settings.ai_configured else None


def get_meta_search(settings: Settings = Depends(get_settings)) -> MetaSearchPort | None:
    """Búsquedas de segmentación de Meta (solo lectura) si la API tiene el token."""
    if not settings.meta_access_token:
        return None
    return MetaGraphClient(settings.meta_access_token, settings.meta_api_version)


def get_proposal_service(
    plans: PlanRepository = Depends(get_plan_repository),
    orgs: OrganizationRepository = Depends(get_org_repository),
    ai: AiRepository = Depends(get_ai_repository),
    llm: LlmPort | None = Depends(get_llm),
    settings: Settings = Depends(get_settings),
    agent_repo: AgentRepository = Depends(get_agent_repository),
    meta: MetaSearchPort | None = Depends(get_meta_search),
) -> ProposalService:
    return ProposalService(plans, orgs, ai, llm, settings, agent_repo, meta)


class ProposalOut(BaseModel):
    id: UUID
    origen: str  # IA | PLANTILLA
    modelo: str
    creada: datetime
    aplicada: datetime | None
    propuesta: Propuesta

    @classmethod
    def of(cls, p: AiProposal) -> "ProposalOut":
        return cls(
            id=p.id,
            origen=p.source,
            modelo=p.model,
            creada=p.created_at,
            aplicada=p.applied_at,
            propuesta=Propuesta.model_validate(p.output),
        )


@router.post(
    "/planes/{plan_id}/propuesta",
    response_model=ProposalOut,
    summary="Generar propuesta de campaña con IA (canales, público y textos)",
    responses={
        404: {"description": "Plan inexistente"},
        429: {"description": "Límite de propuestas por minuto"},
        503: {"description": "Asistente ocupado"},
    },
)
async def propose(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: ProposalService = Depends(get_proposal_service),
) -> ProposalOut:
    return ProposalOut.of(await svc.propose(ctx, plan_id))


@router.get(
    "/planes/{plan_id}/propuesta",
    response_model=ProposalOut,
    summary="Última propuesta generada para el plan",
)
async def latest_proposal(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    svc: ProposalService = Depends(get_proposal_service),
) -> ProposalOut:
    p = await svc.latest(ctx, plan_id)
    if p is None:
        raise NotFoundError("El plan aún no tiene propuestas")
    return ProposalOut.of(p)


@router.post(
    "/planes/{plan_id}/propuesta/{proposal_id}/aplicar",
    response_model=PlanOut,
    summary="Aplicar la propuesta: deja los canales del plan como la propuesta",
    responses={409: {"description": "Plan no editable"}},
)
async def apply_proposal(
    plan_id: UUID,
    proposal_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: ProposalService = Depends(get_proposal_service),
) -> PlanOut:
    return PlanOut.full(await svc.apply(ctx, plan_id, proposal_id))


# ---------- Uso y consumo ----------


class UsageOut(BaseModel):
    desde: date
    hasta: date
    tipo_cambio_pen: float
    totales: dict[str, Any]
    por_dia: list[dict[str, Any]]
    por_modelo: list[dict[str, Any]]


def _num(v: Any) -> Any:
    return float(v) if v is not None and not isinstance(v, (int, str, date)) else v


@router.get(
    "/uso",
    response_model=UsageOut,
    tags=["uso y consumo"],
    summary="Uso de IA y de la plataforma: llamadas, tokens, costo, latencia, errores",
)
async def usage(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    ctx: OrgContext = Depends(get_org_context),
    ai: AiRepository = Depends(get_ai_repository),
    settings: Settings = Depends(get_settings),
) -> UsageOut:
    hasta = hasta or date.today()
    desde = desde or hasta - timedelta(days=29)
    if desde > hasta or (hasta - desde).days > 366:
        raise ValidationAppError("Rango de fechas inválido (máximo 1 año)")
    data = await ai.usage_summary(ctx.org_id, desde, hasta)
    tot = {k: _num(v) for k, v in data["totales"].items()}
    tot["costo_pen"] = round((tot.get("costo_usd") or 0) * settings.usd_to_pen, 4)
    return UsageOut(
        desde=desde,
        hasta=hasta,
        tipo_cambio_pen=settings.usd_to_pen,
        totales=tot,
        por_dia=[{k: _num(v) for k, v in r.items()} for r in data["por_dia"]],
        por_modelo=[{k: _num(v) for k, v in r.items()} for r in data["por_modelo"]],
    )
