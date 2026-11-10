"""Endpoints de planes (documento base, sección 6) + canales y optimización."""

from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.organizations.deps import (
    OrgContext,
    get_org_context,
    get_org_repository,
    get_writable_org_context,
)
from app.modules.organizations.repository import OrganizationRepository
from app.modules.plans.repository import PlanRepository, SqlPlanRepository
from app.modules.plans.schemas import (
    ChannelIn,
    ChannelOut,
    ChannelUpdate,
    EstadoPlan,
    OptimizationOut,
    OptimizeIn,
    OptimizeOut,
    PlanIn,
    PlanOut,
    PlanPage,
    PlanSummaryOut,
)
from app.modules.plans.service import PlanService

router = APIRouter(prefix="/planes", tags=["planes"])


def get_plan_repository(session: AsyncSession = Depends(get_session)) -> PlanRepository:
    return SqlPlanRepository(session)


def get_plan_service(
    plans: PlanRepository = Depends(get_plan_repository),
    orgs: OrganizationRepository = Depends(get_org_repository),
) -> PlanService:
    return PlanService(plans, orgs)


_ERR = {
    400: {"description": "Datos mal formados"},
    401: {"description": "Token ausente o inválido"},
    403: {"description": "Sin acceso a la organización"},
    404: {"description": "Plan inexistente"},
}


@router.post(
    "",
    response_model=PlanOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear plan de marketing",
    responses=_ERR,
)
async def create_plan(
    body: PlanIn,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> PlanOut:
    return PlanOut.full(await svc.create(ctx, body))


@router.get("", response_model=PlanPage, summary="Listar planes de la organización")
async def list_plans(
    estado: EstadoPlan | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    ctx: OrgContext = Depends(get_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> PlanPage:
    items, total = await svc.list(ctx, estado, page, size)
    return PlanPage(items=[PlanSummaryOut.of(p) for p in items], total=total, page=page, size=size)


@router.get("/{plan_id}", response_model=PlanOut, summary="Detalle del plan", responses=_ERR)
async def get_plan(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> PlanOut:
    plan = await svc.get(ctx, plan_id)
    return PlanOut.full(plan, await svc.last_run(plan.id))


@router.put(
    "/{plan_id}",
    response_model=PlanOut,
    summary="Actualizar datos generales",
    responses={
        **_ERR,
        409: {"description": "Estado no editable"},
        422: {"description": "Σ canales > total"},
    },
)
async def update_plan(
    plan_id: UUID,
    body: PlanIn,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> PlanOut:
    return PlanOut.full(await svc.update(ctx, plan_id, body))


@router.delete(
    "/{plan_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar plan (borrado lógico)",
    responses=_ERR,
)
async def delete_plan(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> Response:
    await svc.delete(ctx, plan_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{plan_id}/optimizar-presupuesto",
    response_model=OptimizeOut,
    summary="Optimizar distribución del presupuesto entre canales",
    responses={
        **_ERR,
        409: {"description": "Estado no editable"},
        422: {"description": "Sin canales o presupuesto insuficiente"},
    },
)
async def optimize_plan(
    plan_id: UUID,
    body: OptimizeIn | None = Body(default=None),
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> OptimizeOut:
    mode = (body or OptimizeIn()).modo
    plan, run = await svc.optimize(ctx, plan_id, mode)
    return OptimizeOut(plan=PlanOut.full(plan, run), optimizacion=OptimizationOut.of(run))


# ----- Canales -----


@router.post(
    "/{plan_id}/canales",
    response_model=ChannelOut,
    status_code=status.HTTP_201_CREATED,
    summary="Agregar canal (FACEBOOK | INSTAGRAM | WHATSAPP)",
    responses={
        **_ERR,
        409: {"description": "Canal repetido o estado no editable"},
        422: {"description": "Σ canales > total"},
    },
)
async def add_channel(
    plan_id: UUID,
    body: ChannelIn,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> ChannelOut:
    return ChannelOut.of(await svc.add_channel(ctx, plan_id, body))


@router.put(
    "/{plan_id}/canales/{channel_id}",
    response_model=ChannelOut,
    summary="Editar canal",
    responses={**_ERR, 422: {"description": "Σ canales > total"}},
)
async def update_channel(
    plan_id: UUID,
    channel_id: UUID,
    body: ChannelUpdate,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> ChannelOut:
    return ChannelOut.of(await svc.update_channel(ctx, plan_id, channel_id, body))


@router.delete(
    "/{plan_id}/canales/{channel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Quitar canal",
    responses=_ERR,
)
async def delete_channel(
    plan_id: UUID,
    channel_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: PlanService = Depends(get_plan_service),
) -> Response:
    await svc.delete_channel(ctx, plan_id, channel_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
