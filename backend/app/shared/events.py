"""Outbox de eventos de dominio + despacho a Cloud Tasks.

Flujo: el caso de uso guarda el evento en `domain_events` en la MISMA transacción que el
cambio de negocio → tras el commit se intenta despachar a Cloud Tasks → Cloud Tasks llama al
worker (`POST /internal/events`) con reintentos. Si el despacho falla, el evento queda
PENDING y el barrido del Scheduler lo reintenta. Los handlers deben ser idempotentes.
"""

import base64
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
from sqlalchemy import DateTime, Integer, Text, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import Settings
from app.core.database import translate_db_errors
from app.core.errors import ConflictError
from app.shared.models import Base
from app.shared.types import utcnow

log = logging.getLogger("adaptads.events")

CAMPAIGN_LAUNCH_REQUESTED = "CampaignLaunchRequested"
CAMPAIGN_STATUS_REQUESTED = "CampaignStatusRequested"  # activar / pausar
MAX_ATTEMPTS = 5


@dataclass
class DomainEvent:
    organization_id: UUID
    aggregate_id: UUID
    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    id: UUID = field(default_factory=uuid4)
    status: str = "PENDING"
    attempts: int = 0
    last_error: str | None = None
    created_at: datetime = field(default_factory=utcnow)


class DomainEventModel(Base):
    __tablename__ = "domain_events"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column()
    aggregate_id: Mapped[UUID] = mapped_column()
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EventRepository(Protocol):
    async def add(self, event: DomainEvent) -> None: ...
    async def get(self, event_id: UUID) -> DomainEvent | None: ...
    async def mark_dispatched(self, event_id: UUID) -> None: ...
    async def start_attempt(self, event_id: UUID) -> None: ...
    async def mark_done(self, event_id: UUID) -> None: ...
    async def mark_failed(self, event_id: UUID, error: str, final: bool) -> None: ...
    async def stale(self, limit: int) -> list[DomainEvent]: ...
    async def latest(self, aggregate_id: UUID, type_: str) -> DomainEvent | None: ...
    async def commit(self) -> None: ...


def _event(m: DomainEventModel) -> DomainEvent:
    return DomainEvent(
        id=m.id,
        organization_id=m.organization_id,
        aggregate_id=m.aggregate_id,
        type=m.type,
        payload=m.payload,
        status=m.status,
        attempts=m.attempts,
        last_error=m.last_error,
        created_at=m.created_at,
    )


class SqlEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def add(self, event: DomainEvent) -> None:
        self._s.add(
            DomainEventModel(
                id=event.id,
                organization_id=event.organization_id,
                aggregate_id=event.aggregate_id,
                type=event.type,
                payload=event.payload,
                status=event.status,
                attempts=event.attempts,
                created_at=event.created_at,
            )
        )
        try:
            async with translate_db_errors():
                await self._s.flush()
        except ConflictError as exc:
            await self._s.rollback()  # deja la sesión utilizable
            raise ConflictError("Ya hay una operación igual en curso para este plan") from exc

    async def get(self, event_id: UUID) -> DomainEvent | None:
        m = await self._s.get(DomainEventModel, event_id)
        return _event(m) if m else None

    async def _set(self, event_id: UUID, **values: Any) -> None:
        await self._s.execute(
            update(DomainEventModel).where(DomainEventModel.id == event_id).values(**values)
        )

    async def mark_dispatched(self, event_id: UUID) -> None:
        await self._set(event_id, status="DISPATCHED", dispatched_at=utcnow())

    async def start_attempt(self, event_id: UUID) -> None:
        await self._set(event_id, attempts=DomainEventModel.attempts + 1)

    async def mark_done(self, event_id: UUID) -> None:
        await self._set(event_id, status="DONE", processed_at=utcnow(), last_error=None)

    async def mark_failed(self, event_id: UUID, error: str, final: bool) -> None:
        values: dict[str, Any] = {"last_error": error[:2000]}
        if final:
            values.update(status="FAILED", processed_at=utcnow())
        await self._set(event_id, **values)

    async def stale(self, limit: int) -> list[DomainEvent]:
        now = utcnow()
        rows = await self._s.scalars(
            select(DomainEventModel)
            .where(
                DomainEventModel.attempts < MAX_ATTEMPTS,
                or_(
                    (DomainEventModel.status == "PENDING")
                    & (DomainEventModel.created_at < now - timedelta(minutes=1)),
                    (DomainEventModel.status == "DISPATCHED")
                    & (DomainEventModel.dispatched_at < now - timedelta(minutes=15)),
                ),
            )
            .order_by(DomainEventModel.created_at)
            .limit(limit)
        )
        return [_event(m) for m in rows]

    async def latest(self, aggregate_id: UUID, type_: str) -> DomainEvent | None:
        m = await self._s.scalar(
            select(DomainEventModel)
            .where(DomainEventModel.aggregate_id == aggregate_id, DomainEventModel.type == type_)
            .order_by(DomainEventModel.created_at.desc())
            .limit(1)
        )
        return _event(m) if m else None

    async def commit(self) -> None:
        async with translate_db_errors():
            await self._s.commit()


# ---------------------------------------------------------------------------
# Despachadores
# ---------------------------------------------------------------------------


class EventDispatcher(Protocol):
    async def dispatch(self, event: DomainEvent) -> bool:
        """Encola el evento. True si se encoló; False si debe quedar para el barrido."""
        ...


class NullDispatcher:
    """Local/pruebas: no encola nada; el evento queda PENDING."""

    def __init__(self) -> None:
        self.dispatched: list[DomainEvent] = []

    async def dispatch(self, event: DomainEvent) -> bool:
        self.dispatched.append(event)
        log.info("evento %s (%s) sin Cloud Tasks configurado", event.id, event.type)
        return False


# URL del metadata server de Cloud Run (no es un secreto).
_METADATA = "http://metadata.google.internal/computeMetadata/v1"
_METADATA_TOKEN_URL = f"{_METADATA}/instance/service-accounts/default/token"


class CloudTasksDispatcher:
    """Crea una tarea HTTP en Cloud Tasks vía REST, autenticado con el metadata server de
    Cloud Run (sin dependencias de Google). La tarea llama al worker con un token OIDC."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self._s = settings
        self._http = http

    @property
    def _queue_path(self) -> str:
        s = self._s
        return f"projects/{s.gcp_project}/locations/{s.gcp_region}/queues/{s.tasks_queue}"

    async def _access_token(self, client: httpx.AsyncClient) -> str:
        res = await client.get(_METADATA_TOKEN_URL, headers={"Metadata-Flavor": "Google"})
        res.raise_for_status()
        return res.json()["access_token"]

    async def dispatch(self, event: DomainEvent) -> bool:
        body = json.dumps({"event_id": str(event.id)}).encode()
        task = {
            "task": {
                # Nombre determinista: Cloud Tasks deduplica el mismo intento.
                "name": f"{self._queue_path}/tasks/{event.id.hex}-{event.attempts}",
                "httpRequest": {
                    "httpMethod": "POST",
                    "url": f"{self._s.worker_url.rstrip('/')}/internal/events",
                    "headers": {"Content-Type": "application/json"},
                    "body": base64.b64encode(body).decode(),
                    "oidcToken": {
                        "serviceAccountEmail": self._s.tasks_invoker_sa,
                        "audience": self._s.worker_url.rstrip("/"),
                    },
                },
            }
        }
        client = self._http or httpx.AsyncClient(timeout=10)
        try:
            token = await self._access_token(client)
            res = await client.post(
                f"https://cloudtasks.googleapis.com/v2/{self._queue_path}/tasks",
                json=task,
                headers={"Authorization": f"Bearer {token}"},
            )
            if res.status_code == 409:  # ya existe (deduplicado)
                return True
            res.raise_for_status()
            return True
        except Exception:  # noqa: BLE001 — el barrido reintentará
            log.exception("no se pudo encolar el evento %s", event.id)
            return False
        finally:
            if self._http is None:
                await client.aclose()


async def publish_after_commit(
    events: EventRepository, dispatcher: EventDispatcher, event: DomainEvent
) -> None:
    """Llamar DESPUÉS del commit del caso de uso."""
    if await dispatcher.dispatch(event):
        await events.mark_dispatched(event.id)
        await events.commit()
