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
class PlanCreative:
    plan_id: UUID
    organization_id: UUID
    image_hash: str | None = None
    image_url: str | None = None
    destino_tipo: str = "WHATSAPP"  # WHATSAPP | WEB | LANDING
    destino_url: str | None = None
    landing_id: UUID | None = None
    image_public_url: str | None = None  # copia en R2 (para la landing)
    # Imágenes generadas con IA: [{id, url, mime, puntaje, problemas, intentos}]
    ia_candidatas: list[dict[str, Any]] = field(default_factory=list)
    created_by: UUID | None = None
    id: UUID = field(default_factory=uuid4)
    updated_at: datetime | None = None


class PlanCreativeModel(Base):
    __tablename__ = "plan_creatives"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("plans.id"))
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    image_hash: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(Text)
    destino_tipo: Mapped[str] = mapped_column(Text)
    destino_url: Mapped[str | None] = mapped_column(Text)
    landing_id: Mapped[UUID | None] = mapped_column()
    image_public_url: Mapped[str | None] = mapped_column(Text)
    ia_candidatas: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_by: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CreativeRepository(Protocol):
    async def get(self, org_id: UUID, plan_id: UUID) -> PlanCreative | None: ...
    async def save(self, c: PlanCreative) -> None: ...
    async def commit(self) -> None: ...


class SqlCreativeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def get(self, org_id: UUID, plan_id: UUID) -> PlanCreative | None:
        m = await self._s.scalar(
            select(PlanCreativeModel).where(
                PlanCreativeModel.plan_id == plan_id,
                PlanCreativeModel.organization_id == org_id,
            )
        )
        if m is None:
            return None
        return PlanCreative(
            id=m.id,
            plan_id=m.plan_id,
            organization_id=m.organization_id,
            image_hash=m.image_hash,
            image_url=m.image_url,
            destino_tipo=m.destino_tipo,
            destino_url=m.destino_url,
            landing_id=m.landing_id,
            image_public_url=m.image_public_url,
            ia_candidatas=list(m.ia_candidatas or []),
            created_by=m.created_by,
            updated_at=m.updated_at,
        )

    async def save(self, c: PlanCreative) -> None:
        now = utcnow()
        m = await self._s.get(PlanCreativeModel, c.id)
        if m is None:
            self._s.add(
                PlanCreativeModel(
                    id=c.id,
                    plan_id=c.plan_id,
                    organization_id=c.organization_id,
                    image_hash=c.image_hash,
                    image_url=c.image_url,
                    destino_tipo=c.destino_tipo,
                    destino_url=c.destino_url,
                    landing_id=c.landing_id,
                    image_public_url=c.image_public_url,
                    ia_candidatas=list(c.ia_candidatas),
                    created_by=c.created_by,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            m.image_hash, m.image_url = c.image_hash, c.image_url
            m.destino_tipo, m.destino_url, m.updated_at = c.destino_tipo, c.destino_url, now
            m.landing_id, m.image_public_url = c.landing_id, c.image_public_url
            m.ia_candidatas = [dict(x) for x in c.ia_candidatas]  # reasignar: detecta el cambio
        c.updated_at = now
        await self._s.flush()

    async def commit(self) -> None:
        await self._s.commit()
