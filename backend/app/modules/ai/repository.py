from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, Text, func, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.models import Base
from app.shared.types import utcnow


@dataclass
class AiUsage:
    organization_id: UUID
    feature: str
    model: str
    status: str  # OK | FALLBACK | CACHE | ERROR
    user_id: UUID | None = None
    plan_id: UUID | None = None
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    error: str | None = None
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class AiProposal:
    organization_id: UUID
    plan_id: UUID
    input_hash: str
    input: dict[str, Any]
    output: dict[str, Any]
    source: str  # IA | PLANTILLA
    model: str
    created_by: UUID | None = None
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utcnow)
    applied_at: datetime | None = None


class AiUsageModel(Base):
    __tablename__ = "ai_usage"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    user_id: Mapped[UUID | None] = mapped_column()
    plan_id: Mapped[UUID | None] = mapped_column()
    feature: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    llm_calls: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AiProposalModel(Base):
    __tablename__ = "ai_proposals"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("plans.id"))
    input_hash: Mapped[str] = mapped_column(Text)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB)
    output: Mapped[dict[str, Any]] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    created_by: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AiRepository(Protocol):
    async def add_usage(self, row: AiUsage) -> None: ...
    async def add_proposal(self, p: AiProposal) -> None: ...
    async def get_proposal(self, org_id: UUID, plan_id: UUID, pid: UUID) -> AiProposal | None: ...
    async def latest_proposal(self, org_id: UUID, plan_id: UUID) -> AiProposal | None: ...
    async def latest_applied(self, org_id: UUID, plan_id: UUID) -> AiProposal | None: ...
    async def find_cached(
        self, org_id: UUID, input_hash: str, ttl: timedelta
    ) -> AiProposal | None: ...
    async def mark_applied(self, pid: UUID) -> None: ...
    async def feature_spend_usd(self, feature: str) -> float: ...
    async def feature_count(self, plan_id: UUID, feature: str) -> int: ...
    async def usage_summary(self, org_id: UUID, desde: date, hasta: date) -> dict[str, Any]: ...
    async def commit(self) -> None: ...


def _proposal(m: AiProposalModel) -> AiProposal:
    return AiProposal(
        id=m.id,
        organization_id=m.organization_id,
        plan_id=m.plan_id,
        input_hash=m.input_hash,
        input=m.input,
        output=m.output,
        source=m.source,
        model=m.model,
        created_by=m.created_by,
        created_at=m.created_at,
        applied_at=m.applied_at,
    )


_SUMMARY_SQL = text(
    """
    with u as (
      select * from ai_usage
      where organization_id = :org and created_at >= :desde and created_at < :hasta
    )
    select
      (select count(*) from u) as solicitudes,
      (select coalesce(sum(llm_calls), 0) from u) as llamadas_llm,
      (select coalesce(sum(input_tokens), 0) from u) as tokens_entrada,
      (select coalesce(sum(output_tokens), 0) from u) as tokens_salida,
      (select coalesce(sum(cost_usd), 0) from u) as costo_usd,
      (select percentile_cont(0.5) within group (order by latency_ms)
         from u where status in ('OK', 'FALLBACK')) as latencia_p50,
      (select percentile_cont(0.95) within group (order by latency_ms)
         from u where status in ('OK', 'FALLBACK')) as latencia_p95,
      (select count(*) from u where status = 'ERROR') as errores,
      (select count(*) from u where status = 'FALLBACK') as respaldos,
      (select count(*) from u where status = 'CACHE') as desde_cache,
      (select count(*) from optimization_runs r join plans p on p.id = r.plan_id
         where p.organization_id = :org and r.created_at >= :desde and r.created_at < :hasta)
         as optimizaciones,
      (select count(*) from domain_events e
         where e.organization_id = :org and e.type = 'CampaignLaunchRequested'
           and e.created_at >= :desde and e.created_at < :hasta) as lanzamientos
    """
)

_BY_DAY_SQL = text(
    """
    select (created_at at time zone 'America/Lima')::date as fecha,
           count(*) as solicitudes,
           sum(input_tokens + output_tokens) as tokens,
           sum(cost_usd) as costo_usd
    from ai_usage
    where organization_id = :org and created_at >= :desde and created_at < :hasta
    group by 1 order by 1
    """
)

_BY_MODEL_SQL = text(
    """
    select model, status, count(*) as solicitudes,
           sum(input_tokens) as tokens_entrada, sum(output_tokens) as tokens_salida,
           sum(cost_usd) as costo_usd
    from ai_usage
    where organization_id = :org and created_at >= :desde and created_at < :hasta
    group by 1, 2 order by 3 desc
    """
)


class SqlAiRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def add_usage(self, row: AiUsage) -> None:
        self._s.add(AiUsageModel(**row.__dict__))

    async def feature_spend_usd(self, feature: str) -> float:
        """Gasto total (todas las organizaciones) de una función: tope global de imágenes."""
        v = await self._s.scalar(
            select(func.coalesce(func.sum(AiUsageModel.cost_usd), 0)).where(
                AiUsageModel.feature == feature
            )
        )
        return float(v or 0)

    async def feature_count(self, plan_id: UUID, feature: str) -> int:
        v = await self._s.scalar(
            select(func.count()).where(
                AiUsageModel.plan_id == plan_id,
                AiUsageModel.feature == feature,
                AiUsageModel.status == "OK",
            )
        )
        return int(v or 0)

    async def add_proposal(self, p: AiProposal) -> None:
        self._s.add(AiProposalModel(**p.__dict__))

    async def get_proposal(self, org_id: UUID, plan_id: UUID, pid: UUID) -> AiProposal | None:
        m = await self._s.scalar(
            select(AiProposalModel).where(
                AiProposalModel.id == pid,
                AiProposalModel.plan_id == plan_id,
                AiProposalModel.organization_id == org_id,
            )
        )
        return _proposal(m) if m else None

    async def latest_applied(self, org_id: UUID, plan_id: UUID) -> AiProposal | None:
        m = await self._s.scalar(
            select(AiProposalModel)
            .where(
                AiProposalModel.plan_id == plan_id,
                AiProposalModel.organization_id == org_id,
                AiProposalModel.applied_at.is_not(None),
            )
            .order_by(AiProposalModel.applied_at.desc())
            .limit(1)
        )
        return _proposal(m) if m else None

    async def latest_proposal(self, org_id: UUID, plan_id: UUID) -> AiProposal | None:
        m = await self._s.scalar(
            select(AiProposalModel)
            .where(AiProposalModel.plan_id == plan_id, AiProposalModel.organization_id == org_id)
            .order_by(AiProposalModel.created_at.desc())
            .limit(1)
        )
        return _proposal(m) if m else None

    async def find_cached(self, org_id: UUID, input_hash: str, ttl: timedelta) -> AiProposal | None:
        m = await self._s.scalar(
            select(AiProposalModel)
            .where(
                AiProposalModel.organization_id == org_id,
                AiProposalModel.input_hash == input_hash,
                AiProposalModel.source == "IA",
                AiProposalModel.created_at >= utcnow() - ttl,
            )
            .order_by(AiProposalModel.created_at.desc())
            .limit(1)
        )
        return _proposal(m) if m else None

    async def mark_applied(self, pid: UUID) -> None:
        await self._s.execute(
            update(AiProposalModel).where(AiProposalModel.id == pid).values(applied_at=utcnow())
        )

    async def usage_summary(self, org_id: UUID, desde: date, hasta: date) -> dict[str, Any]:
        params = {
            "org": org_id,
            # Días calendario de Lima (UTC-5) → rango UTC con zona horaria.
            "desde": datetime.combine(desde, time(5, 0), tzinfo=UTC),
            "hasta": datetime.combine(hasta + timedelta(days=1), time(5, 0), tzinfo=UTC),
        }
        totals = (await self._s.execute(_SUMMARY_SQL, params)).mappings().one()
        by_day = (await self._s.execute(_BY_DAY_SQL, params)).mappings().all()
        by_model = (await self._s.execute(_BY_MODEL_SQL, params)).mappings().all()
        return {
            "totales": dict(totals),
            "por_dia": [dict(r) for r in by_day],
            "por_modelo": [dict(r) for r in by_model],
        }

    async def commit(self) -> None:
        await self._s.commit()
