"""Rutas internas del servicio worker (Cloud Run privado: solo Cloud Tasks / Scheduler).

Solo se montan con APP_ROLE=worker|all. La autenticación la hace Cloud Run (IAM invoker):
el servicio no permite `allUsers`, y Cloud Tasks / Scheduler llaman con token OIDC.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_session
from app.modules.adaptive.repository import SqlAdaptiveRepository
from app.modules.adaptive.service import AdaptiveService
from app.modules.agent.repository import SqlAgentRepository
from app.modules.ai.repository import SqlAiRepository
from app.modules.landings.repository import SqlLandingRepository
from app.modules.meta.graph import MetaAdsPort, MetaGraphClient
from app.modules.meta.launch import LaunchCampaignHandler
from app.modules.meta.repository import SqlMetaCampaignRepository
from app.modules.meta.router import get_event_dispatcher
from app.modules.meta.status import CampaignStatusHandler
from app.modules.plans.repository import SqlPlanRepository
from app.shared.events import (
    CAMPAIGN_LAUNCH_REQUESTED,
    CAMPAIGN_STATUS_REQUESTED,
    MAX_ATTEMPTS,
    EventDispatcher,
    SqlEventRepository,
)

log = logging.getLogger("adaptads.worker")
router = APIRouter(prefix="/internal", include_in_schema=False)


def get_meta_ads(settings: Settings = Depends(get_settings)) -> MetaAdsPort:
    return MetaGraphClient(
        settings.meta_access_token,
        settings.meta_api_version,
        validate_only=settings.meta_validate_only,
    )


class EventIn(BaseModel):
    event_id: UUID


@router.post("/events")
async def process_event(
    body: EventIn,
    session: AsyncSession = Depends(get_session),
    ads: MetaAdsPort = Depends(get_meta_ads),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    events = SqlEventRepository(session)
    event = await events.get(body.event_id)
    if event is None or event.status in ("DONE", "FAILED"):
        return {"status": "skip"}

    await events.start_attempt(event.id)
    await events.commit()

    if event.type == CAMPAIGN_LAUNCH_REQUESTED:
        aplicada = await SqlAiRepository(session).latest_applied(
            event.organization_id, event.aggregate_id
        )
        handler = LaunchCampaignHandler(
            SqlPlanRepository(session),
            SqlMetaCampaignRepository(session),
            ads,
            settings,
            publico=(aplicada.output.get("publico") if aplicada else None),
        )
        try:
            outcome = await handler.handle(event)
            errors, transient = outcome.errors, outcome.transient
        except Exception as exc:  # noqa: BLE001
            log.exception("fallo procesando %s", event.id)
            await session.rollback()
            errors, transient = [f"{type(exc).__name__}: {exc}"], True
    elif event.type == CAMPAIGN_STATUS_REQUESTED:
        status_handler = CampaignStatusHandler(
            SqlPlanRepository(session), SqlMetaCampaignRepository(session), ads
        )
        try:
            res = await status_handler.handle(event)
            errors, transient = res.errors, res.transient
            for w in res.warnings:
                log.warning("evento %s: %s", event.id, w)
        except Exception as exc:  # noqa: BLE001
            log.exception("fallo procesando %s", event.id)
            await session.rollback()
            errors, transient = [f"{type(exc).__name__}: {exc}"], True
    else:
        errors, transient = [f"Tipo de evento desconocido: {event.type}"], False

    if not errors:
        await events.mark_done(event.id)
        await events.commit()
        return {"status": "done"}

    final = not transient or event.attempts + 1 >= MAX_ATTEMPTS
    await events.mark_failed(event.id, " | ".join(errors), final=final)
    await events.commit()
    if not final:
        # 503 → Cloud Tasks reintenta con backoff.
        raise HTTPException(status_code=503, detail="reintentar")
    return {"status": "failed"}


@router.post("/cron/dispatch-pending")
async def dispatch_pending(
    session: AsyncSession = Depends(get_session),
    dispatcher: EventDispatcher = Depends(get_event_dispatcher),
) -> dict[str, int]:
    """Barrido (Cloud Scheduler): reencola eventos que no se despacharon o quedaron colgados."""
    events = SqlEventRepository(session)
    sent = 0
    for event in await events.stale(limit=20):
        if await dispatcher.dispatch(event):
            await events.mark_dispatched(event.id)
            sent += 1
    await events.commit()
    return {"reencolados": sent}


@router.post("/cron/sync-insights")
async def sync_insights(
    session: AsyncSession = Depends(get_session),
    ads: MetaAdsPort = Depends(get_meta_ads),
) -> dict[str, int]:
    """Cada hora (Cloud Scheduler): métricas reales de Meta y, una vez al día, el ciclo
    adaptativo (pausar variantes, mover presupuesto, predecir; memoria al terminar)."""
    svc = AdaptiveService(
        SqlPlanRepository(session),
        SqlMetaCampaignRepository(session),
        SqlAdaptiveRepository(session),
        ads,  # type: ignore[arg-type]  # MetaGraphClient implementa ambos puertos
        SqlAgentRepository(session),
        landings=SqlLandingRepository(session),
    )
    return await svc.sync_all()


@router.post("/cron/keepalive")
async def keepalive(session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    """Evita que Supabase Free pause el proyecto por inactividad."""
    await session.execute(text("select 1"))
    return {"status": "ok"}
