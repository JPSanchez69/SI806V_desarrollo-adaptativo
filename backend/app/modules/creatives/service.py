"""Creativos del plan: foto (subida a Meta), destino del clic y vista previa de los anuncios.

Los textos, titulares y CTA vienen de la propuesta aplicada (o la última propuesta). Cada
variante de texto se convertirá en un anuncio (A/B) al lanzar.
"""

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import httpx

from app.core.config import Settings
from app.core.errors import (
    BusinessRuleError,
    NotFoundError,
    ServiceUnavailableError,
    UpstreamError,
    ValidationAppError,
)
from app.modules.ai.repository import AiRepository, AiUsage
from app.modules.creatives.ai_images import ImageGenError, ImageGenPort, generar_con_autocritica
from app.modules.creatives.repository import CreativeRepository, PlanCreative
from app.modules.landings.storage import LandingPublisherPort, StorageError
from app.modules.meta.graph import MetaImagePort
from app.modules.organizations.deps import OrgContext
from app.modules.plans.repository import PlanRepository

MAX_BYTES = 8 * 1024 * 1024
FEATURE_IMAGEN = "IMAGEN_IA"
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
    descripcion: str = ""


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
            out.append(
                Anuncio(
                    tipo,
                    i + 1,
                    ((c or {}).get("titular") or "")[:40],
                    t,
                    cta,
                    ((c or {}).get("descripcion") or "")[:30],
                )
            )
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
        image_gen: ImageGenPort | None = None,
    ) -> None:
        self._plans = plans
        self._creatives = creatives
        self._ai = ai
        self._images = images
        self._s = settings
        self._pub = publisher  # copia pública de la foto en R2 (para las landings)
        self._gen = image_gen  # imágenes generadas con IA (si el crédito cubre Vertex)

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
            "ia_disponible": self._ia_disponible(),
            "ia_candidatas": [{k: v for k, v in x.items() if k != "mime"} for x in c.ia_candidatas],
        }

    # ---- Imágenes generadas con IA ----

    def _ia_disponible(self) -> bool:
        return bool(
            self._s.ai_images_enabled
            and self._gen is not None
            and self._pub is not None
            and self._s.landing_base_url
        )

    async def generate_ai(self, ctx: OrgContext, plan_id: UUID) -> None:
        """Genera una candidata (con autocrítica) a partir de la intención de la campaña."""
        if not self._ia_disponible():
            raise ServiceUnavailableError(
                "La generación de imágenes con IA no está activa. Sube una foto del negocio."
            )
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        usadas = await self._ai.feature_count(plan_id, FEATURE_IMAGEN)
        if usadas >= self._s.ai_images_per_plan:
            raise BusinessRuleError(
                "AI_IMAGE_LIMIT",
                f"Ya se generaron {usadas} imágenes para este plan; elige una o sube una foto",
            )
        if await self._ai.feature_spend_usd(FEATURE_IMAGEN) >= self._s.ai_images_budget_usd:
            raise BusinessRuleError(
                "AI_IMAGE_BUDGET",
                "Se alcanzó el tope de gasto en imágenes con IA; sube una foto del negocio",
            )
        c = await self._get(ctx, plan_id)
        ctx_img = await self._contexto_imagen(ctx, plan)
        usage = AiUsage(
            organization_id=ctx.org_id,
            user_id=ctx.user_id,
            plan_id=plan_id,
            feature=FEATURE_IMAGEN,
            model=self._s.ai_image_model,
            status="OK",
        )
        try:
            img = await generar_con_autocritica(self._gen, self._s, ctx_img)  # type: ignore[arg-type]
        except ImageGenError as exc:
            usage.status, usage.error = "ERROR", str(exc)[:500]
            await self._ai.add_usage(usage)
            await self._ai.commit()
            raise UpstreamError("vertex", "No se pudo generar la imagen; intenta de nuevo") from exc
        usage.llm_calls = img.intentos * 2
        usage.cost_usd = img.costo_usd
        usage.latency_ms = img.latencia_ms
        await self._ai.add_usage(usage)
        ext = "png" if img.mime == "image/png" else "jpg"
        nombre = f"{uuid4().hex}.{ext}"
        await self._pub.put(f"img/{nombre}", img.data, img.mime)  # type: ignore[union-attr]
        c.ia_candidatas = [
            *c.ia_candidatas,
            {
                "id": nombre.split(".")[0],
                "url": f"{self._s.landing_base_url.rstrip('/')}/img/{nombre}",
                "mime": img.mime,
                "puntaje": img.puntaje,
                "problemas": img.problemas,
                "intentos": img.intentos,
            },
        ]
        await self._creatives.save(c)
        await self._creatives.commit()
        await self._ai.commit()

    async def use_ai(self, ctx: OrgContext, plan_id: UUID, cand_id: str) -> None:
        """Usa una candidata como foto de los anuncios: se sube a la biblioteca de Meta."""
        c = await self._get(ctx, plan_id)
        cand = next((x for x in c.ia_candidatas if x.get("id") == cand_id), None)
        if cand is None:
            raise NotFoundError("Esa imagen no existe")
        try:
            async with httpx.AsyncClient(timeout=30) as http:
                res = await http.get(cand["url"])
                res.raise_for_status()
        except httpx.HTTPError as exc:
            raise UpstreamError("r2", "No se pudo leer la imagen generada") from exc
        await self.upload_image(
            ctx, plan_id, f"ia-{cand_id}.jpg", cand.get("mime") or "image/jpeg", res.content
        )

    async def _contexto_imagen(self, ctx: OrgContext, plan: Any) -> dict[str, Any]:
        prop = await self._ai.latest_applied(ctx.org_id, plan.id) or await self._ai.latest_proposal(
            ctx.org_id, plan.id
        )
        out = prop.output if prop else {}
        canales = out.get("canales") or []
        textos = [t for x in canales for t in (x.get("textos") or [])]
        pub = out.get("publico") or {}
        publico = None
        if pub:
            lugares = ", ".join((pub.get("ubicaciones") or [])[:3])
            publico = f"{pub.get('edad_min')}–{pub.get('edad_max')} años, {lugares}".strip(", ")
        return {
            "rubro": ctx.organization.industry_code,
            "ciudad": ((pub.get("ubicaciones") or [None])[0]) if pub else None,
            "oferta": plan.descripcion_negocio or plan.nombre,
            "objetivo": plan.objetivo,
            "publico": publico,
            "mensaje": textos[0] if textos else None,
        }
