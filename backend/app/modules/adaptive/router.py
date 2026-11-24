"""Resultados, decisiones del agente y campaña de demostración."""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.errors import NotFoundError
from app.modules.adaptive.repository import AdaptiveRepository, SqlAdaptiveRepository
from app.modules.adaptive.service import DemoService
from app.modules.organizations.deps import OrgContext, get_org_context, get_writable_org_context
from app.modules.plans.repository import PlanRepository
from app.modules.plans.router import get_plan_repository
from app.modules.plans.schemas import PlanOut

router = APIRouter(prefix="/planes", tags=["adaptativo"])


def get_adaptive_repository(session: AsyncSession = Depends(get_session)) -> AdaptiveRepository:
    return SqlAdaptiveRepository(session)


class DecisionOut(BaseModel):
    id: UUID
    tipo: str
    motivo: str
    detalle: dict[str, Any]
    aplicada: bool
    simulada: bool
    dia: date
    creada: datetime


class DiaOut(BaseModel):
    fecha: date
    impresiones: int
    clics: int
    gasto: Decimal
    resultados: int


class SerieOut(BaseModel):
    tipo_canal: str
    variante: int
    impresiones: int
    clics: int
    gasto: Decimal
    resultados: int
    ctr: float
    costo_por_resultado: Decimal | None


class ResultadosOut(BaseModel):
    simulado: bool
    dias: list[DiaOut]
    anuncios: list[SerieOut]
    totales: DiaOut | None
    prediccion: dict[str, Any] | None


@router.post(
    "/demo",
    response_model=PlanOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear la campaña de demostración (métricas SIMULADAS; nunca se publica en Meta)",
    responses={200: {"description": "Ya existía: se devuelve la misma"}},
)
async def create_demo(
    response: Response,
    ctx: OrgContext = Depends(get_writable_org_context),
    plans: PlanRepository = Depends(get_plan_repository),
    repo: AdaptiveRepository = Depends(get_adaptive_repository),
) -> PlanOut:
    plan, creado = await DemoService(plans, repo).create(ctx)
    if not creado:
        response.status_code = status.HTTP_200_OK
    full = await plans.get(ctx.org_id, plan.id)
    return PlanOut.full(full or plan)


async def _plan(ctx: OrgContext, plans: PlanRepository, plan_id: UUID):
    plan = await plans.get(ctx.org_id, plan_id)
    if plan is None:
        raise NotFoundError()
    return plan


@router.get(
    "/{plan_id}/decisiones",
    response_model=list[DecisionOut],
    summary="Historial de decisiones del agente (qué hizo y por qué)",
)
async def list_decisions(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    plans: PlanRepository = Depends(get_plan_repository),
    repo: AdaptiveRepository = Depends(get_adaptive_repository),
) -> list[DecisionOut]:
    await _plan(ctx, plans, plan_id)
    return [
        DecisionOut(
            id=d.id,
            tipo=d.tipo,
            motivo=d.motivo,
            detalle=d.detalle,
            aplicada=d.aplicada,
            simulada=d.fuente == "SIMULADA",
            dia=d.dia,
            creada=d.created_at,
        )
        for d in await repo.list_decisions(plan_id)
    ]


@router.get(
    "/{plan_id}/resultados",
    response_model=ResultadosOut,
    summary="Métricas por día y por anuncio, con la última predicción del agente",
)
async def results(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    plans: PlanRepository = Depends(get_plan_repository),
    repo: AdaptiveRepository = Depends(get_adaptive_repository),
) -> ResultadosOut:
    plan = await _plan(ctx, plans, plan_id)
    fuente = "SIMULADA" if plan.es_demo else "REAL"
    rows = await repo.list_insights(plan.id, fuente)

    def _acc() -> list[Any]:
        return [0, 0, Decimal("0"), 0]

    dias: dict[date, list[Any]] = defaultdict(_acc)
    anuncios: dict[tuple[str, int], list[Any]] = defaultdict(_acc)
    for r in rows:
        for acc in (dias[r.fecha], anuncios[(r.tipo_canal, r.variante)]):
            acc[0] += r.impresiones
            acc[1] += r.clics
            acc[2] += r.gasto
            acc[3] += r.resultados

    def _dia(f: date, a: list[Any]) -> DiaOut:
        return DiaOut(fecha=f, impresiones=a[0], clics=a[1], gasto=a[2], resultados=a[3])

    tot = _acc()
    for a in dias.values():
        for i in range(4):
            tot[i] += a[i]
    prediccion = next(
        (d.detalle for d in await repo.list_decisions(plan.id, limit=50) if d.tipo == "PREDICCION"),
        None,
    )
    return ResultadosOut(
        simulado=plan.es_demo,
        dias=[_dia(f, dias[f]) for f in sorted(dias)],
        anuncios=[
            SerieOut(
                tipo_canal=k[0],
                variante=k[1],
                impresiones=a[0],
                clics=a[1],
                gasto=a[2],
                resultados=a[3],
                ctr=round(a[1] / a[0], 4) if a[0] else 0.0,
                costo_por_resultado=(a[2] / a[3]).quantize(Decimal("0.01")) if a[3] else None,
            )
            for k, a in sorted(anuncios.items())
        ],
        totales=_dia(max(dias), tot) if dias else None,
        prediccion=prediccion,
    )
