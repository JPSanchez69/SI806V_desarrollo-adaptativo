from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, Text, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.agent.profile import BusinessProfile
from app.shared.models import Base
from app.shared.types import utcnow


@dataclass
class StoredProfile:
    profile: BusinessProfile
    version: int
    completeness: float
    updated_at: datetime | None = None


@dataclass
class AgentSession:
    organization_id: UUID
    plan_id: UUID | None = None
    state: str = "DESCUBRIR"  # DESCUBRIR | DIAGNOSTICADO | CERRADA
    messages: list[dict[str, Any]] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    pending_question: dict[str, Any] | None = None
    diagnosis: dict[str, Any] | None = None
    campana: dict[str, Any] = field(default_factory=dict)  # presupuesto, dias (asistente)
    created_by: UUID | None = None
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utcnow)


class BusinessProfileModel(Base):
    __tablename__ = "business_profiles"

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    completeness: Mapped[float] = mapped_column(Numeric(4, 3))
    version: Mapped[int] = mapped_column(Integer)
    updated_by: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AgentSessionModel(Base):
    __tablename__ = "agent_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    plan_id: Mapped[UUID | None] = mapped_column()
    state: Mapped[str] = mapped_column(Text)
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    asked: Mapped[list[str]] = mapped_column(JSONB)
    pending_question: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    diagnosis: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    campana: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_by: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AgentRepository(Protocol):
    async def get_profile(self, org_id: UUID) -> StoredProfile | None: ...
    async def save_profile(
        self, org_id: UUID, profile: BusinessProfile, completeness: float, user_id: UUID | None
    ) -> StoredProfile: ...
    async def add_session(self, s: AgentSession) -> None: ...
    async def get_session(self, org_id: UUID, session_id: UUID) -> AgentSession | None: ...
    async def save_session(self, s: AgentSession) -> None: ...
    async def latest_diagnosis(self, org_id: UUID) -> dict[str, Any] | None: ...
    async def commit(self) -> None: ...


def _session(m: AgentSessionModel) -> AgentSession:
    return AgentSession(
        id=m.id,
        organization_id=m.organization_id,
        plan_id=m.plan_id,
        state=m.state,
        messages=list(m.messages or []),
        asked=list(m.asked or []),
        pending_question=m.pending_question,
        diagnosis=m.diagnosis,
        campana=dict(m.campana or {}),
        created_by=m.created_by,
        created_at=m.created_at,
    )


class SqlAgentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def get_profile(self, org_id: UUID) -> StoredProfile | None:
        m = await self._s.get(BusinessProfileModel, org_id)
        if m is None:
            return None
        return StoredProfile(
            BusinessProfile.model_validate(m.data), m.version, float(m.completeness), m.updated_at
        )

    async def save_profile(
        self, org_id: UUID, profile: BusinessProfile, completeness: float, user_id: UUID | None
    ) -> StoredProfile:
        now = utcnow()
        data = profile.model_dump(exclude_none=True)
        m = await self._s.get(BusinessProfileModel, org_id)
        if m is None:
            m = BusinessProfileModel(
                organization_id=org_id,
                data=data,
                completeness=completeness,
                version=1,
                updated_by=user_id,
                created_at=now,
                updated_at=now,
            )
            self._s.add(m)
        else:
            m.data, m.completeness, m.version = data, completeness, m.version + 1
            m.updated_by, m.updated_at = user_id, now
        await self._s.flush()
        return StoredProfile(profile, m.version, completeness, now)

    async def add_session(self, s: AgentSession) -> None:
        now = utcnow()
        self._s.add(
            AgentSessionModel(
                id=s.id,
                organization_id=s.organization_id,
                plan_id=s.plan_id,
                state=s.state,
                messages=s.messages,
                asked=s.asked,
                pending_question=s.pending_question,
                diagnosis=s.diagnosis,
                campana=dict(s.campana),
                created_by=s.created_by,
                created_at=s.created_at,
                updated_at=now,
            )
        )

    async def get_session(self, org_id: UUID, session_id: UUID) -> AgentSession | None:
        m = await self._s.scalar(
            select(AgentSessionModel).where(
                AgentSessionModel.id == session_id, AgentSessionModel.organization_id == org_id
            )
        )
        return _session(m) if m else None

    async def save_session(self, s: AgentSession) -> None:
        m = await self._s.get(AgentSessionModel, s.id)
        if m is None:
            await self.add_session(s)
            return
        # Reasignar listas/dicts (no mutar) para que SQLAlchemy detecte el cambio en JSONB.
        m.state = s.state
        m.messages = list(s.messages)
        m.asked = list(s.asked)
        m.pending_question = dict(s.pending_question) if s.pending_question else None
        m.diagnosis = dict(s.diagnosis) if s.diagnosis else None
        m.plan_id = s.plan_id
        m.campana = dict(s.campana)
        m.updated_at = utcnow()

    async def latest_diagnosis(self, org_id: UUID) -> dict[str, Any] | None:
        m = await self._s.scalar(
            select(AgentSessionModel)
            .where(
                AgentSessionModel.organization_id == org_id,
                AgentSessionModel.diagnosis.is_not(None),
            )
            .order_by(AgentSessionModel.updated_at.desc())
            .limit(1)
        )
        return m.diagnosis if m else None

    async def commit(self) -> None:
        await self._s.commit()
