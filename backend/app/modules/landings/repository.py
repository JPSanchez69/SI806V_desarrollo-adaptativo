from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Integer, Text, and_, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.models import Base
from app.shared.types import utcnow


@dataclass
class LandingPage:
    organization_id: UUID
    intent_key: str
    slug: str
    objetivo: str  # VENTAS | LEADS | RECONOCIMIENTO
    oferta: str
    version: int = 1
    estado: str = "GENERATING"
    url: str | None = None
    contenido: dict[str, Any] = field(default_factory=dict)
    last_error: str | None = None
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)


@dataclass
class Lead:
    organization_id: UUID
    landing_id: UUID
    nombre: str
    telefono: str
    plan_id: UUID | None = None
    mensaje: str | None = None
    utm_source: str | None = None
    utm_campaign: str | None = None
    utm_content: str | None = None
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utcnow)


class LandingModel(Base):
    __tablename__ = "landing_pages"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column()
    intent_key: Mapped[str] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(Text)
    objetivo: Mapped[str] = mapped_column(Text)
    oferta: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer)
    estado: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    contenido: Mapped[dict[str, Any]] = mapped_column(JSONB)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LeadModel(Base):
    __tablename__ = "leads"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column()
    landing_id: Mapped[UUID] = mapped_column()
    plan_id: Mapped[UUID | None] = mapped_column()
    nombre: Mapped[str] = mapped_column(Text)
    telefono: Mapped[str] = mapped_column(Text)
    mensaje: Mapped[str | None] = mapped_column(Text)
    utm_source: Mapped[str | None] = mapped_column(Text)
    utm_campaign: Mapped[str | None] = mapped_column(Text)
    utm_content: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


_LANDING_FIELDS = (
    "organization_id", "intent_key", "slug", "objetivo", "oferta", "version", "estado", "url",
    "contenido", "last_error", "created_at", "updated_at",
)  # fmt: skip


def _landing(m: LandingModel) -> LandingPage:
    return LandingPage(id=m.id, **{f: getattr(m, f) for f in _LANDING_FIELDS})


class LandingRepository(Protocol):
    async def by_intent(self, org_id: UUID, intent_key: str) -> LandingPage | None: ...
    async def by_slug(self, slug: str) -> LandingPage | None: ...
    async def get(self, org_id: UUID, landing_id: UUID) -> LandingPage | None: ...
    async def save(self, landing: LandingPage) -> None: ...
    async def add_lead(self, lead: Lead) -> None: ...
    async def list_leads(
        self, org_id: UUID, plan_id: UUID | None, landing_id: UUID | None = None
    ) -> list[Lead]: ...
    async def leads_by_ad(self, plan_id: UUID) -> dict[tuple[str, int, date], int]: ...
    async def commit(self) -> None: ...


def parse_utm_content(value: str | None) -> tuple[str, int] | None:
    """ "FACEBOOK-v2" → ("FACEBOOK", 2)."""
    if not value or "-v" not in value:
        return None
    canal, _, var = value.rpartition("-v")
    return (canal, int(var)) if var.isdigit() and canal else None


class SqlLandingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def by_intent(self, org_id: UUID, intent_key: str) -> LandingPage | None:
        m = await self._s.scalar(
            select(LandingModel).where(
                LandingModel.organization_id == org_id, LandingModel.intent_key == intent_key
            )
        )
        return _landing(m) if m else None

    async def by_slug(self, slug: str) -> LandingPage | None:
        m = await self._s.scalar(select(LandingModel).where(LandingModel.slug == slug))
        return _landing(m) if m else None

    async def get(self, org_id: UUID, landing_id: UUID) -> LandingPage | None:
        m = await self._s.get(LandingModel, landing_id)
        return _landing(m) if m and m.organization_id == org_id else None

    async def save(self, landing: LandingPage) -> None:
        landing.updated_at = utcnow()
        m = await self._s.get(LandingModel, landing.id)
        if m is None:
            self._s.add(
                LandingModel(id=landing.id, **{f: getattr(landing, f) for f in _LANDING_FIELDS})
            )
        else:
            for f in _LANDING_FIELDS:
                setattr(m, f, getattr(landing, f))
        await self._s.flush()

    async def add_lead(self, lead: Lead) -> None:
        self._s.add(LeadModel(**lead.__dict__))
        await self._s.flush()

    async def list_leads(
        self, org_id: UUID, plan_id: UUID | None, landing_id: UUID | None = None
    ) -> list[Lead]:
        """Contactos del plan: los que trajo un anuncio (utm_campaign) y, si se indica la
        landing del plan, también las visitas directas a ella (sin plan atribuido)."""
        q = select(LeadModel).where(LeadModel.organization_id == org_id)
        if plan_id is not None:
            cond = LeadModel.plan_id == plan_id
            if landing_id is not None:
                cond = or_(
                    cond, and_(LeadModel.plan_id.is_(None), LeadModel.landing_id == landing_id)
                )
            q = q.where(cond)
        rows = await self._s.scalars(q.order_by(LeadModel.created_at.desc()).limit(200))
        return [Lead(**{k: getattr(m, k) for k in Lead.__dataclass_fields__}) for m in rows]

    async def leads_by_ad(self, plan_id: UUID) -> dict[tuple[str, int, date], int]:
        dia = func.date(func.timezone("America/Lima", LeadModel.created_at))
        rows = await self._s.execute(
            select(LeadModel.utm_content, dia, func.count())
            .where(LeadModel.plan_id == plan_id)
            .group_by(LeadModel.utm_content, dia)
        )
        out: dict[tuple[str, int, date], int] = defaultdict(int)
        for utm, d, n in rows:
            key = parse_utm_content(utm)
            if key:
                out[(key[0], key[1], d)] += int(n)
        return dict(out)

    async def commit(self) -> None:
        await self._s.commit()
