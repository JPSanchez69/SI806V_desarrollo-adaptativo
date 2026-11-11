from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Text, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.models import Base
from app.shared.types import utcnow


@dataclass
class MetaCampaign:
    plan_id: UUID
    channel_id: UUID
    tipo_canal: str = ""
    meta_campaign_id: str | None = None
    meta_adset_id: str | None = None
    meta_ads: list[dict[str, Any]] = field(default_factory=list)  # [{variante, creative_id, ad_id}]
    status: str = "DRAFT"
    last_error: str | None = None
    id: UUID | None = None
    updated_at: datetime | None = None


class MetaCampaignModel(Base):
    __tablename__ = "meta_campaigns"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("plans.id"))
    channel_id: Mapped[UUID] = mapped_column(ForeignKey("plan_channels.id"))
    meta_campaign_id: Mapped[str | None] = mapped_column(Text)
    meta_adset_id: Mapped[str | None] = mapped_column(Text)
    meta_creative_id: Mapped[str | None] = mapped_column(Text)
    meta_ad_id: Mapped[str | None] = mapped_column(Text)
    meta_ads: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MetaCampaignRepository(Protocol):
    async def list_for_plan(self, plan_id: UUID) -> list[MetaCampaign]: ...
    async def save(self, row: MetaCampaign) -> None: ...
    async def commit(self) -> None: ...


class SqlMetaCampaignRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def list_for_plan(self, plan_id: UUID) -> list[MetaCampaign]:
        rows = await self._s.scalars(
            select(MetaCampaignModel)
            .where(MetaCampaignModel.plan_id == plan_id)
            .order_by(MetaCampaignModel.created_at)
        )
        return [
            MetaCampaign(
                id=m.id,
                plan_id=m.plan_id,
                channel_id=m.channel_id,
                meta_campaign_id=m.meta_campaign_id,
                meta_adset_id=m.meta_adset_id,
                meta_ads=list(m.meta_ads or []),
                status=m.status,
                last_error=m.last_error,
                updated_at=m.updated_at,
            )
            for m in rows
        ]

    async def save(self, row: MetaCampaign) -> None:
        now = utcnow()
        if row.id is None:
            row.id = uuid4()
            self._s.add(
                MetaCampaignModel(
                    id=row.id,
                    plan_id=row.plan_id,
                    channel_id=row.channel_id,
                    meta_campaign_id=row.meta_campaign_id,
                    meta_adset_id=row.meta_adset_id,
                    meta_ads=list(row.meta_ads),
                    status=row.status,
                    last_error=row.last_error,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            m = await self._s.get(MetaCampaignModel, row.id)
            if m is None:
                raise LookupError(f"meta_campaign {row.id} no existe")
            m.meta_campaign_id = row.meta_campaign_id
            m.meta_adset_id = row.meta_adset_id
            m.meta_ads = [dict(a) for a in row.meta_ads]  # reasignar: SQLAlchemy detecta el cambio
            m.status = row.status
            m.last_error = row.last_error
        row.updated_at = now
        await self._s.flush()

    async def commit(self) -> None:
        await self._s.commit()
