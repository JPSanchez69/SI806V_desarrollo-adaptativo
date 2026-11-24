from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_session
from app.modules.ai.repository import AiRepository
from app.modules.ai.router import get_ai_repository
from app.modules.creatives.repository import CreativeRepository, SqlCreativeRepository
from app.modules.creatives.service import MAX_BYTES, CreativeService
from app.modules.landings.storage import LandingPublisherPort, get_landing_publisher
from app.modules.meta.graph import MetaGraphClient, MetaImagePort
from app.modules.organizations.deps import OrgContext, get_org_context, get_writable_org_context
from app.modules.plans.repository import PlanRepository
from app.modules.plans.router import get_plan_repository

router = APIRouter(prefix="/planes", tags=["anuncios"])


def get_creative_repository(session: AsyncSession = Depends(get_session)) -> CreativeRepository:
    return SqlCreativeRepository(session)


def get_meta_images(settings: Settings = Depends(get_settings)) -> MetaImagePort | None:
    if not settings.meta_access_token:
        return None
    return MetaGraphClient(settings.meta_access_token, settings.meta_api_version)


def get_creative_service(
    plans: PlanRepository = Depends(get_plan_repository),
    creatives: CreativeRepository = Depends(get_creative_repository),
    ai: AiRepository = Depends(get_ai_repository),
    images: MetaImagePort | None = Depends(get_meta_images),
    settings: Settings = Depends(get_settings),
    publisher: LandingPublisherPort | None = Depends(get_landing_publisher),
) -> CreativeService:
    return CreativeService(plans, creatives, ai, images, settings, publisher)


class DestinoIn(BaseModel):
    tipo: Literal["WHATSAPP", "WEB"]  # la landing se elige con POST /planes/{id}/landing
    url: str | None = None


@router.get(
    "/{plan_id}/creativos",
    summary="Vista previa de los anuncios (imagen, textos por canal, destino) y qué falta",
)
async def preview(
    plan_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    svc: CreativeService = Depends(get_creative_service),
) -> dict[str, Any]:
    return await svc.preview(ctx, plan_id)


@router.post(
    "/{plan_id}/creativos/imagen",
    summary=f"Subir la foto de los anuncios (JPG/PNG, máx. {MAX_BYTES // 1024 // 1024} MB)",
)
async def upload_image(
    plan_id: UUID,
    imagen: UploadFile = File(...),
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: CreativeService = Depends(get_creative_service),
) -> dict[str, Any]:
    data = await imagen.read(MAX_BYTES + 1)
    await svc.upload_image(ctx, plan_id, imagen.filename or "foto", imagen.content_type or "", data)
    return await svc.preview(ctx, plan_id)


@router.put("/{plan_id}/creativos/destino", summary="Destino del clic: WhatsApp del negocio o web")
async def set_destino(
    plan_id: UUID,
    body: DestinoIn,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: CreativeService = Depends(get_creative_service),
) -> dict[str, Any]:
    await svc.set_destino(ctx, plan_id, body.tipo, body.url)
    return await svc.preview(ctx, plan_id)
