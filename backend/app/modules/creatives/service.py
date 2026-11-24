"""Creativos del plan: foto (subida a Meta), destino del clic y vista previa de los anuncios.

Los textos, titulares y CTA vienen de la propuesta aplicada (o la última propuesta). Cada
variante de texto se convertirá en un anuncio (A/B) al lanzar.
"""

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.config import Settings
from app.core.errors import BusinessRuleError, NotFoundError, ValidationAppError
from app.modules.ai.repository import AiRepository
from app.modules.creatives.repository import CreativeRepository, PlanCreative
from app.modules.landings.storage import LandingPublisherPort, StorageError
from app.modules.meta.graph import MetaImagePort
from app.modules.organizations.deps import OrgContext
from app.modules.plans.repository import PlanRepository

MAX_BYTES = 8 * 1024 * 1024
TIPOS_IMAGEN = {"image/jpeg": "jpg", "image/png": "png"}


def whatsapp_link(numero: str | None) -> str | None:
    """+51 987 654 321 / 987654321 → https://wa.me/51987654321 (Perú por defecto)."""
    digits = re.sub(r"\D", "", numero or "")
    if not digits:
        return None
    if len(digits) == 9:  # celular peruano sin código de país
        digits = "51" + digits
    return f"https://wa.me/{digits}"


@dataclass
class Anuncio:
    tipo_canal: str
    variante: int
    titular: str
    texto: str
    cta: str


def anuncios_desde_propuesta(
    output: dict[str, Any] | None, canales_plan: list[str]
) -> list[Anuncio]:
    """Variantes por canal del plan; si un canal no está en la propuesta, texto genérico."""
    por_canal = {c["tipo_canal"]: c for c in (output or {}).get("canales", [])}
    out: list[Anuncio] = []
    for tipo in canales_plan:
        c = por_canal.get(tipo)
        textos = (c or {}).get("textos") or ["Conoce lo que tenemos para ti"]
        cta = (c or {}).get("cta") or ("WHATSAPP_MESSAGE" if tipo == "WHATSAPP" else "LEARN_MORE")
        for i, t in enumerate(textos[:3]):
            out.append(Anuncio(tipo, i + 1, ((c or {}).get("titular") or "")[:40], t, cta))
    return out


class CreativeService:
    def __init__(
        self,
        plans: PlanRepository,
        creatives: CreativeRepository,
        ai: AiRepository,
        images: MetaImagePort | None,
        settings: Settings,
        publisher: "LandingPublisherPort | None" = None,
    ) -> None:
        self._plans = plans
        self._creatives = creatives
        self._ai = ai
        self._images = images
        self._s = settings
        self._pub = publisher  # copia pública de la foto en R2 (para las landings)

    async def _get(self, ctx: OrgContext, plan_id: UUID) -> PlanCreative:
        if await self._plans.get(ctx.org_id, plan_id) is None:
            raise NotFoundError()
        c = await self._creatives.get(ctx.org_id, plan_id)
        return c or PlanCreative(
            plan_id=plan_id, organization_id=ctx.org_id, created_by=ctx.user_id
        )

    def destino(self, ctx: OrgContext, c: PlanCreative) -> str | None:
        if c.destino_tipo in ("WEB", "LANDING"):
            return c.destino_url
        return whatsapp_link(ctx.organization.whatsapp_number)

    async def upload_image(
        self, ctx: OrgContext, plan_id: UUID, filename: str, content_type: str, data: bytes
    ) -> PlanCreative:
        if content_type not in TIPOS_IMAGEN:
            raise ValidationAppError("La imagen debe ser JPG o PNG")
        if not data or len(data) > MAX_BYTES:
            raise ValidationAppError("La imagen debe pesar entre 1 byte y 8 MB")
        if self._images is None or not self._s.meta_ad_account_id:
            raise BusinessRuleError(
                "META_NOT_CONFIGURED", "La integración con Meta no está configurada"
            )
        c = await self._get(ctx, plan_id)
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename or "foto")[:60]
        img = await self._images.upload_image(self._s.meta_ad_account_id, safe, data)
        c.image_hash, c.image_url = img["hash"], img["url"]
        if self._pub is not None and self._s.landing_base_url:
            ext = TIPOS_IMAGEN[content_type]
            try:
                await self._pub.put(f"img/{img['hash']}.{ext}", data, content_type)
                c.image_public_url = (
                    f"{self._s.landing_base_url.rstrip('/')}/img/{img['hash']}.{ext}"
                )
            except StorageError:
                c.image_public_url = None  # la landing usará la URL de Meta
        await self._creatives.save(c)
        await self._creatives.commit()
        return c

    async def set_destino(
        self, ctx: OrgContext, plan_id: UUID, tipo: str, url: str | None
    ) -> PlanCreative:
        if tipo == "WEB" and not (url and url.startswith(("https://", "http://"))):
            raise ValidationAppError("Indica una URL válida (https://...)")
        if tipo == "WHATSAPP" and not whatsapp_link(ctx.organization.whatsapp_number):
            raise BusinessRuleError(
                "NO_WHATSAPP", "Registra el WhatsApp del negocio en tu organización"
            )
        c = await self._get(ctx, plan_id)
        c.destino_tipo, c.destino_url = tipo, (url if tipo == "WEB" else None)
        await self._creatives.save(c)
        await self._creatives.commit()
        return c

    async def preview(self, ctx: OrgContext, plan_id: UUID) -> dict[str, Any]:
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        c = await self._creatives.get(ctx.org_id, plan_id) or PlanCreative(
            plan_id=plan_id, organization_id=ctx.org_id
        )
        prop = await self._ai.latest_applied(ctx.org_id, plan_id) or await self._ai.latest_proposal(
            ctx.org_id, plan_id
        )
        anuncios = anuncios_desde_propuesta(
            prop.output if prop else None, [ch.tipo_canal for ch in plan.channels]
        )
        destino = self.destino(ctx, c)
        faltan = [
            m
            for m, ok in (
                ("Sube una foto del negocio o producto", bool(c.image_hash)),
                ("Define el destino (WhatsApp o web)", bool(destino)),
                ("Agrega canales al plan", bool(plan.channels)),
            )
            if not ok
        ]
        return {
            "imagen_url": c.image_url,
            "tiene_imagen": bool(c.image_hash),
            "destino_tipo": c.destino_tipo,
            "destino_url": destino,
            "pagina": ctx.organization.name,
            "anuncios": [a.__dict__ for a in anuncios],
            "listo": not faltan,
            "faltan": faltan,
        }
