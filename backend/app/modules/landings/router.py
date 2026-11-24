from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_session
from app.core.errors import NotFoundError, RateLimitError
from app.modules.agent.deps import get_agent_repository
from app.modules.agent.repository import AgentRepository
from app.modules.ai.repository import AiRepository
from app.modules.ai.router import get_ai_repository
from app.modules.creatives.repository import CreativeRepository
from app.modules.creatives.router import get_creative_repository
from app.modules.landings.repository import LandingPage, LandingRepository, SqlLandingRepository
from app.modules.landings.service import (
    CloudflareTurnstile,
    LandingService,
    LeadService,
    TurnstilePort,
)
from app.modules.landings.storage import LandingPublisherPort, get_landing_publisher
from app.modules.organizations.deps import OrgContext, get_org_context, get_writable_org_context
from app.modules.plans.repository import PlanRepository
from app.modules.plans.router import get_plan_repository
from app.shared.ratelimit import SlidingWindowLimiter

router = APIRouter(prefix="/planes", tags=["landings"])
public_router = APIRouter(prefix="/public/landings", tags=["público"])

_lead_limiter: SlidingWindowLimiter | None = None


def get_landing_repository(session: AsyncSession = Depends(get_session)) -> LandingRepository:
    return SqlLandingRepository(session)


def get_turnstile(settings: Settings = Depends(get_settings)) -> TurnstilePort | None:
    return (
        CloudflareTurnstile(settings.turnstile_secret_key)
        if settings.turnstile_secret_key
        else None
    )


def get_landing_service(
    landings: LandingRepository = Depends(get_landing_repository),
    plans: PlanRepository = Depends(get_plan_repository),
    creatives: CreativeRepository = Depends(get_creative_repository),
    ai: AiRepository = Depends(get_ai_repository),
    settings: Settings = Depends(get_settings),
    publisher: LandingPublisherPort | None = Depends(get_landing_publisher),
    agent: AgentRepository = Depends(get_agent_repository),
) -> LandingService:
    return LandingService(landings, plans, creatives, ai, settings, publisher, agent)


class LandingOut(BaseModel):
    id: UUID
    slug: str
    url: str | None
    objetivo: str
    version: int
    estado: str
    formulario: bool
    actualizada: datetime

    @classmethod
    def of(cls, l: LandingPage) -> "LandingOut":  # noqa: E741
        return cls(
            id=l.id,
            slug=l.slug,
            url=l.url,
            objetivo=l.objetivo,
            version=l.version,
            estado=l.estado,
            formulario=bool(l.contenido.get("formulario")),
            actualizada=l.updated_at,
        )


class LeadOut(BaseModel):
    id: UUID
    nombre: str
    telefono: str
    mensaje: str | None
    anuncio: str | None
    creado: datetime


@router.get("/{plan_id}/landing", response_model=LandingOut, summary="Landing del plan")
async def get_landing(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    svc: LandingService = Depends(get_landing_service),
) -> LandingOut:
    landing = await svc.for_plan(ctx, plan_id)
    if landing is None:
        raise NotFoundError("El plan aún no tiene landing")
    return LandingOut.of(landing)


@router.post(
    "/{plan_id}/landing",
    response_model=LandingOut,
    summary="Generar/republicar la landing de la intención del plan y usarla como destino",
)
async def publish_landing(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: LandingService = Depends(get_landing_service),
) -> LandingOut:
    return LandingOut.of(await svc.ensure_for_plan(ctx, plan_id))


@router.get("/{plan_id}/leads", response_model=list[LeadOut], summary="Contactos del plan")
async def list_leads(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    plans: PlanRepository = Depends(get_plan_repository),
    landings: LandingRepository = Depends(get_landing_repository),
    creatives: CreativeRepository = Depends(get_creative_repository),
) -> list[LeadOut]:
    if await plans.get(ctx.org_id, plan_id) is None:
        raise NotFoundError()
    c = await creatives.get(ctx.org_id, plan_id)
    landing_id = c.landing_id if c else None
    return [
        LeadOut(
            id=x.id,
            nombre=x.nombre,
            telefono=x.telefono,
            mensaje=x.mensaje,
            anuncio=x.utm_content,
            creado=x.created_at,
        )
        for x in await landings.list_leads(ctx.org_id, plan_id, landing_id)
    ]


def _ip(request: Request) -> str | None:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else None)


@public_router.post(
    "/{slug}/leads",
    summary="Formulario de la landing (público, con Turnstile y límite por IP)",
    response_class=RedirectResponse,
    status_code=303,
)
async def submit_lead(
    slug: str,
    request: Request,
    plans: PlanRepository = Depends(get_plan_repository),
    landings: LandingRepository = Depends(get_landing_repository),
    turnstile: TurnstilePort | None = Depends(get_turnstile),
    settings: Settings = Depends(get_settings),
) -> Any:
    global _lead_limiter
    if _lead_limiter is None:
        _lead_limiter = SlidingWindowLimiter(settings.lead_rate_per_minute, 60)
    if _lead_limiter.check(f"{_ip(request)}:{slug}") is not None:
        raise RateLimitError("Demasiados envíos; inténtalo en un minuto")
    raw = await request.form()
    # El token de Turnstile mide más de 1.000 caracteres: no se recorta (antes se truncaba
    # a 600 y Cloudflare lo rechazaba siempre). Los demás campos se limitan en el servicio.
    form = {
        k: v[:4096] if k == "cf-turnstile-response" else v[:600]
        for k, v in raw.items()
        if isinstance(v, str)
    }
    destino = await LeadService(landings, plans, turnstile).submit(slug, form, _ip(request))
    return RedirectResponse(destino, status_code=303)
