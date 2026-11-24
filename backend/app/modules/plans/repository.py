from typing import Protocol
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import translate_db_errors
from app.modules.plans.domain import Channel, OptimizationRun, Plan
from app.shared.models import OptimizationRunModel, PlanChannelModel, PlanModel


class PlanRepository(Protocol):
    """Puerto de persistencia de planes (hexagonal). Siempre filtra por organización."""

    async def get(self, org_id: UUID, plan_id: UUID) -> Plan | None: ...
    async def search(
        self, org_id: UUID, estado: str | None, limit: int, offset: int
    ) -> tuple[list[Plan], int]: ...
    async def add(self, plan: Plan) -> None: ...
    async def update(self, plan: Plan) -> None: ...
    async def add_channel(self, channel: Channel) -> None: ...
    async def update_channel(self, channel: Channel) -> None: ...
    async def delete_channel(self, channel_id: UUID) -> None: ...
    async def add_run(self, run: OptimizationRun) -> None: ...
    async def latest_run(self, plan_id: UUID) -> OptimizationRun | None: ...
    async def commit(self) -> None: ...


_PLAN_FIELDS = (
    "nombre",
    "objetivo",
    "presupuesto_total",
    "moneda",
    "fecha_inicio",
    "fecha_fin",
    "estado",
    "descripcion_negocio",
    "updated_at",
    "deleted_at",
)
_CHANNEL_FIELDS = (
    "tipo_canal",
    "objetivo",
    "budget_type",
    "presupuesto_asignado",
    "alcance_estimado",
    "updated_at",
)


def _channel(m: PlanChannelModel) -> Channel:
    return Channel(
        id=m.id,
        plan_id=m.plan_id,
        tipo_canal=m.tipo_canal,
        objetivo=m.objetivo,
        budget_type=m.budget_type,
        presupuesto_asignado=m.presupuesto_asignado,
        alcance_estimado=m.alcance_estimado,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _plan(m: PlanModel, channels: list[Channel]) -> Plan:
    return Plan(
        id=m.id,
        organization_id=m.organization_id,
        nombre=m.nombre,
        objetivo=m.objetivo,
        presupuesto_total=m.presupuesto_total,
        moneda=m.moneda,
        fecha_inicio=m.fecha_inicio,
        fecha_fin=m.fecha_fin,
        estado=m.estado,
        descripcion_negocio=m.descripcion_negocio,
        created_by=m.created_by,
        created_at=m.created_at,
        updated_at=m.updated_at,
        deleted_at=m.deleted_at,
        channels=channels,
        es_demo=bool(m.es_demo),
    )


class SqlPlanRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def _channels_for(self, plan_ids: list[UUID]) -> dict[UUID, list[Channel]]:
        out: dict[UUID, list[Channel]] = {pid: [] for pid in plan_ids}
        if plan_ids:
            rows = await self._s.scalars(
                select(PlanChannelModel)
                .where(PlanChannelModel.plan_id.in_(plan_ids))
                .order_by(PlanChannelModel.created_at)
            )
            for m in rows:
                out[m.plan_id].append(_channel(m))
        return out

    async def get(self, org_id: UUID, plan_id: UUID) -> Plan | None:
        m = await self._s.scalar(
            select(PlanModel).where(
                PlanModel.id == plan_id,
                PlanModel.organization_id == org_id,
                PlanModel.deleted_at.is_(None),
            )
        )
        if m is None:
            return None
        return _plan(m, (await self._channels_for([m.id]))[m.id])

    async def search(
        self, org_id: UUID, estado: str | None, limit: int, offset: int
    ) -> tuple[list[Plan], int]:
        conds = [PlanModel.organization_id == org_id, PlanModel.deleted_at.is_(None)]
        if estado:
            conds.append(PlanModel.estado == estado)
        total = await self._s.scalar(select(func.count()).select_from(PlanModel).where(*conds))
        rows = list(
            await self._s.scalars(
                select(PlanModel)
                .where(*conds)
                .order_by(PlanModel.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        channels = await self._channels_for([m.id for m in rows])
        return [_plan(m, channels[m.id]) for m in rows], int(total or 0)

    async def add(self, plan: Plan) -> None:
        self._s.add(
            PlanModel(
                id=plan.id,
                organization_id=plan.organization_id,
                created_by=plan.created_by,
                created_at=plan.created_at,
                es_demo=plan.es_demo,
                **{f: getattr(plan, f) for f in _PLAN_FIELDS},
            )
        )

    async def update(self, plan: Plan) -> None:
        async with translate_db_errors():
            await self._s.execute(
                update(PlanModel)
                .where(PlanModel.id == plan.id)
                .values(**{f: getattr(plan, f) for f in _PLAN_FIELDS})
            )

    async def add_channel(self, channel: Channel) -> None:
        async with translate_db_errors():
            self._s.add(
                PlanChannelModel(
                    id=channel.id,
                    plan_id=channel.plan_id,
                    created_at=channel.created_at,
                    **{f: getattr(channel, f) for f in _CHANNEL_FIELDS},
                )
            )
            await self._s.flush()

    async def update_channel(self, channel: Channel) -> None:
        async with translate_db_errors():
            await self._s.execute(
                update(PlanChannelModel)
                .where(PlanChannelModel.id == channel.id)
                .values(**{f: getattr(channel, f) for f in _CHANNEL_FIELDS})
            )

    async def delete_channel(self, channel_id: UUID) -> None:
        await self._s.execute(delete(PlanChannelModel).where(PlanChannelModel.id == channel_id))

    async def add_run(self, run: OptimizationRun) -> None:
        self._s.add(OptimizationRunModel(**run.__dict__))

    async def latest_run(self, plan_id: UUID) -> OptimizationRun | None:
        m = await self._s.scalar(
            select(OptimizationRunModel)
            .where(OptimizationRunModel.plan_id == plan_id)
            .order_by(OptimizationRunModel.created_at.desc())
            .limit(1)
        )
        if m is None:
            return None
        return OptimizationRun(
            id=m.id,
            plan_id=m.plan_id,
            mode=m.mode,
            algorithm=m.algorithm,
            input=m.input,
            output=m.output,
            explanation=m.explanation,
            created_by=m.created_by,
            created_at=m.created_at,
        )

    async def commit(self) -> None:
        async with translate_db_errors():
            await self._s.commit()
