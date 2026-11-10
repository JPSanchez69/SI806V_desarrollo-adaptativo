"""Casos de uso de planes y canales. Orquesta dominio + puertos; no conoce HTTP ni SQL."""

from uuid import UUID, uuid4

from app.core.errors import ConflictError, NotFoundError
from app.modules.optimization.engine import ChannelInput, optimize_rules_v1
from app.modules.organizations.deps import OrgContext
from app.modules.organizations.repository import OrganizationRepository
from app.modules.plans.domain import Channel, OptimizationRun, Plan
from app.modules.plans.repository import PlanRepository
from app.modules.plans.schemas import ChannelIn, ChannelUpdate, PlanIn
from app.shared.types import utcnow


class PlanService:
    def __init__(self, plans: PlanRepository, orgs: OrganizationRepository) -> None:
        self._plans = plans
        self._orgs = orgs

    # ----- Planes -----

    async def get(self, ctx: OrgContext, plan_id: UUID) -> Plan:
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        return plan

    async def last_run(self, plan_id: UUID) -> OptimizationRun | None:
        return await self._plans.latest_run(plan_id)

    async def list(
        self, ctx: OrgContext, estado: str | None, page: int, size: int
    ) -> tuple[list[Plan], int]:
        return await self._plans.search(ctx.org_id, estado, size, (page - 1) * size)

    async def create(self, ctx: OrgContext, data: PlanIn) -> Plan:
        now = utcnow()
        plan = Plan(
            id=uuid4(),
            organization_id=ctx.org_id,
            nombre=data.nombre,
            objetivo=data.objetivo,
            presupuesto_total=data.presupuesto_total,
            moneda=data.moneda or ctx.organization.currency,
            fecha_inicio=data.fecha_inicio,
            fecha_fin=data.fecha_fin,
            estado="BORRADOR",
            descripcion_negocio=data.descripcion_negocio,
            created_by=ctx.user_id,
            created_at=now,
            updated_at=now,
        )
        await self._plans.add(plan)
        await self._plans.commit()
        return plan

    async def update(self, ctx: OrgContext, plan_id: UUID, data: PlanIn) -> Plan:
        plan = await self.get(ctx, plan_id)
        plan.ensure_editable()
        plan.ensure_budget(total=data.presupuesto_total)
        if data.presupuesto_total != plan.presupuesto_total:
            plan.invalidate_optimization()
        plan.nombre = data.nombre
        plan.objetivo = data.objetivo
        plan.presupuesto_total = data.presupuesto_total
        plan.moneda = data.moneda or plan.moneda
        plan.fecha_inicio = data.fecha_inicio
        plan.fecha_fin = data.fecha_fin
        plan.descripcion_negocio = data.descripcion_negocio
        plan.updated_at = utcnow()
        await self._plans.update(plan)
        await self._plans.commit()
        return plan

    async def delete(self, ctx: OrgContext, plan_id: UUID) -> None:
        plan = await self.get(ctx, plan_id)
        plan.deleted_at = plan.updated_at = utcnow()
        await self._plans.update(plan)
        await self._plans.commit()

    # ----- Canales -----

    async def add_channel(self, ctx: OrgContext, plan_id: UUID, data: ChannelIn) -> Channel:
        plan = await self.get(ctx, plan_id)
        plan.ensure_editable()
        if any(c.tipo_canal == data.tipo_canal for c in plan.channels):
            raise ConflictError(f"El plan ya tiene el canal {data.tipo_canal}")
        plan.ensure_budget(new_amount=data.presupuesto_asignado)
        now = utcnow()
        channel = Channel(
            id=uuid4(),
            plan_id=plan.id,
            tipo_canal=data.tipo_canal,
            objetivo=data.objetivo or plan.objetivo,
            budget_type=data.budget_type,
            presupuesto_asignado=data.presupuesto_asignado,
            alcance_estimado=data.alcance_estimado,
            created_at=now,
            updated_at=now,
        )
        await self._plans.add_channel(channel)
        await self._touch(plan)
        await self._plans.commit()
        return channel

    async def update_channel(
        self, ctx: OrgContext, plan_id: UUID, channel_id: UUID, data: ChannelUpdate
    ) -> Channel:
        plan = await self.get(ctx, plan_id)
        plan.ensure_editable()
        channel = plan.channel(channel_id)
        if channel is None:
            raise NotFoundError()
        if data.presupuesto_asignado is not None:
            plan.ensure_budget(replacing=channel.id, new_amount=data.presupuesto_asignado)
            channel.presupuesto_asignado = data.presupuesto_asignado
        for f in ("objetivo", "budget_type", "alcance_estimado"):
            value = getattr(data, f)
            if value is not None:
                setattr(channel, f, value)
        channel.updated_at = utcnow()
        await self._plans.update_channel(channel)
        await self._touch(plan)
        await self._plans.commit()
        return channel

    async def delete_channel(self, ctx: OrgContext, plan_id: UUID, channel_id: UUID) -> None:
        plan = await self.get(ctx, plan_id)
        plan.ensure_editable()
        if plan.channel(channel_id) is None:
            raise NotFoundError()
        await self._plans.delete_channel(channel_id)
        plan.channels = [c for c in plan.channels if c.id != channel_id]
        await self._touch(plan)
        await self._plans.commit()

    async def _touch(self, plan: Plan) -> None:
        plan.invalidate_optimization()
        plan.updated_at = utcnow()
        await self._plans.update(plan)

    # ----- Optimización (núcleo adaptativo) -----

    async def optimize(
        self, ctx: OrgContext, plan_id: UUID, mode: str
    ) -> tuple[Plan, OptimizationRun]:
        plan = await self.get(ctx, plan_id)
        plan.ensure_editable()
        industry = (
            await self._orgs.get_industry(ctx.organization.industry_code)
            if ctx.organization.industry_code
            else None
        )
        result = optimize_rules_v1(
            total=plan.presupuesto_total,
            moneda=plan.moneda,
            dias=plan.dias,
            channels=[
                ChannelInput(c.tipo_canal, c.objetivo, c.presupuesto_asignado)
                for c in plan.channels
            ],
            industry_code=industry.code if industry else None,
            industry_weights=industry.default_weights if industry else None,
        )
        now = utcnow()
        run = OptimizationRun(
            id=uuid4(),
            plan_id=plan.id,
            mode=mode,
            algorithm=result.algorithm,
            input=result.inputs,
            output=result.output_json(),
            explanation=result.explanation,
            created_by=ctx.user_id,
            created_at=now,
        )
        if mode == "APLICAR":
            by_type = {a.tipo_canal: a for a in result.allocations}
            # Primero los canales que bajan y luego los que suben: el trigger de BD valida
            # Σ ≤ total después de cada UPDATE y no debe ver un estado intermedio excedido.
            ordered = sorted(
                plan.channels,
                key=lambda c: by_type[c.tipo_canal].despues - c.presupuesto_asignado,
            )
            for c in ordered:
                a = by_type[c.tipo_canal]
                c.presupuesto_asignado = a.despues
                c.alcance_estimado = a.alcance_estimado
                c.updated_at = now
                await self._plans.update_channel(c)
            plan.estado = "OPTIMIZADO"
            plan.updated_at = now
            await self._plans.update(plan)
        await self._plans.add_run(run)
        await self._plans.commit()
        return plan, run
