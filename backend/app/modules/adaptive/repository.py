"""Persistencia del ciclo adaptativo: métricas por anuncio y decisiones del agente."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Date, DateTime, Integer, Numeric, Text, delete, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.adaptive.engine import InsightRow
from app.shared.models import Base, PlanModel
from app.shared.types import utcnow


@dataclass
class AgentDecision:
    organization_id: UUID
    plan_id: UUID
    tipo: str
    motivo: str
    detalle: dict[str, Any] = field(default_factory=dict)
    aplicada: bool = False
    fuente: str = "REAL"
    dia: date = field(default_factory=date.today)
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utcnow)


class AdInsightModel(Base):
    __tablename__ = "ad_insights"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column()
    plan_id: Mapped[UUID] = mapped_column()
    tipo_canal: Mapped[str] = mapped_column(Text)
    variante: Mapped[int] = mapped_column(Integer)
    ad_id: Mapped[str | None] = mapped_column(Text)
    fecha: Mapped[date] = mapped_column(Date)
    impresiones: Mapped[int] = mapped_column(Integer)
    alcance: Mapped[int] = mapped_column(Integer)
    clics: Mapped[int] = mapped_column(Integer)
    gasto: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    resultados: Mapped[int] = mapped_column(Integer)
    fuente: Mapped[str] = mapped_column(Text)


class AgentDecisionModel(Base):
    __tablename__ = "agent_decisions"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column()
    plan_id: Mapped[UUID] = mapped_column()
    tipo: Mapped[str] = mapped_column(Text)
    detalle: Mapped[dict[str, Any]] = mapped_column(JSONB)
    motivo: Mapped[str] = mapped_column(Text)
    aplicada: Mapped[bool] = mapped_column(Boolean)
    fuente: Mapped[str] = mapped_column(Text)
    dia: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AdaptiveRepository(Protocol):
    async def upsert_insights(
        self,
        org_id: UUID,
        plan_id: UUID,
        rows: list[InsightRow],
        fuente: str,
        ad_ids: dict[tuple[str, int], str] | None = None,
    ) -> None: ...
    async def list_insights(self, plan_id: UUID, fuente: str) -> list[InsightRow]: ...
    async def add_decisions(self, items: list[AgentDecision]) -> None: ...
    async def list_decisions(self, plan_id: UUID, limit: int = 100) -> list[AgentDecision]: ...
    async def clear_plan(self, plan_id: UUID) -> None: ...
    async def plans_to_sync(self) -> list[tuple[UUID, UUID]]: ...
    async def commit(self) -> None: ...


class SqlAdaptiveRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def upsert_insights(
        self,
        org_id: UUID,
        plan_id: UUID,
        rows: list[InsightRow],
        fuente: str,
        ad_ids: dict[tuple[str, int], str] | None = None,
    ) -> None:
        if not rows:
            return
        values = [
            {
                "id": uuid4(),
                "organization_id": org_id,
                "plan_id": plan_id,
                "tipo_canal": r.tipo_canal,
                "variante": r.variante,
                "ad_id": (ad_ids or {}).get((r.tipo_canal, r.variante)),
                "fecha": r.fecha,
                "impresiones": r.impresiones,
                "alcance": r.alcance,
                "clics": r.clics,
                "gasto": r.gasto,
                "resultados": r.resultados,
                "fuente": fuente,
            }
            for r in rows
        ]
        stmt = insert(AdInsightModel).values(values)
        cols = ("ad_id", "impresiones", "alcance", "clics", "gasto", "resultados")
        await self._s.execute(
            stmt.on_conflict_do_update(
                constraint="ad_insights_dia_uq",
                set_={c: stmt.excluded[c] for c in cols},
            )
        )

    async def list_insights(self, plan_id: UUID, fuente: str) -> list[InsightRow]:
        rows = await self._s.scalars(
            select(AdInsightModel)
            .where(AdInsightModel.plan_id == plan_id, AdInsightModel.fuente == fuente)
            .order_by(AdInsightModel.fecha)
        )
        return [
            InsightRow(
                tipo_canal=m.tipo_canal,
                variante=m.variante,
                fecha=m.fecha,
                impresiones=m.impresiones,
                clics=m.clics,
                gasto=m.gasto,
                resultados=m.resultados,
                alcance=m.alcance,
            )
            for m in rows
        ]

    async def add_decisions(self, items: list[AgentDecision]) -> None:
        for d in items:
            self._s.add(
                AgentDecisionModel(
                    id=d.id,
                    organization_id=d.organization_id,
                    plan_id=d.plan_id,
                    tipo=d.tipo,
                    detalle=d.detalle,
                    motivo=d.motivo,
                    aplicada=d.aplicada,
                    fuente=d.fuente,
                    dia=d.dia,
                    created_at=d.created_at,
                )
            )
        await self._s.flush()

    async def list_decisions(self, plan_id: UUID, limit: int = 100) -> list[AgentDecision]:
        rows = await self._s.scalars(
            select(AgentDecisionModel)
            .where(AgentDecisionModel.plan_id == plan_id)
            .order_by(AgentDecisionModel.dia.desc(), AgentDecisionModel.created_at.desc())
            .limit(limit)
        )
        return [
            AgentDecision(
                id=m.id,
                organization_id=m.organization_id,
                plan_id=m.plan_id,
                tipo=m.tipo,
                motivo=m.motivo,
                detalle=m.detalle,
                aplicada=m.aplicada,
                fuente=m.fuente,
                dia=m.dia,
                created_at=m.created_at,
            )
            for m in rows
        ]

    async def clear_plan(self, plan_id: UUID) -> None:
        await self._s.execute(delete(AdInsightModel).where(AdInsightModel.plan_id == plan_id))
        await self._s.execute(
            delete(AgentDecisionModel).where(AgentDecisionModel.plan_id == plan_id)
        )

    async def plans_to_sync(self) -> list[tuple[UUID, UUID]]:
        """(organización, plan) de campañas reales en Meta: activas o en pausa."""
        rows = await self._s.execute(
            select(PlanModel.organization_id, PlanModel.id).where(
                PlanModel.estado.in_(("ACTIVO", "PAUSADO")),
                PlanModel.es_demo.is_(False),
                PlanModel.deleted_at.is_(None),
            )
        )
        return [(r[0], r[1]) for r in rows]

    async def commit(self) -> None:
        await self._s.commit()
