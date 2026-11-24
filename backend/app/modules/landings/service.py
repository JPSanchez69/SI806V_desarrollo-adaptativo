"""Landings por intención (docs/08 §7.1).

Clave de intención = oferta normalizada + tipo de landing (según el objetivo del plan),
por organización. Planes con la misma intención reutilizan la MISMA URL (se publica una
versión nueva en el mismo slug); un objetivo distinto crea otra landing automáticamente.
"""

import hashlib
import logging
import secrets
from typing import Any, Protocol
from uuid import UUID

import httpx

from app.core.config import Settings
from app.core.errors import BusinessRuleError, NotFoundError, ValidationAppError
from app.modules.agent.repository import AgentRepository
from app.modules.ai.repository import AiRepository
from app.modules.creatives.repository import CreativeRepository, PlanCreative
from app.modules.creatives.service import whatsapp_link
from app.modules.landings.render import familia, normalizar_oferta, render_landing, slugify
from app.modules.landings.repository import LandingPage, LandingRepository, Lead
from app.modules.landings.storage import LandingPublisherPort, StorageError
from app.modules.organizations.deps import OrgContext
from app.modules.plans.repository import PlanRepository

log = logging.getLogger("adaptads.landings")


class TurnstilePort(Protocol):
    async def verify(self, token: str, ip: str | None) -> bool: ...


class CloudflareTurnstile:
    URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

    def __init__(self, secret: str) -> None:
        self._secret = secret

    async def verify(self, token: str, ip: str | None) -> bool:
        if not token:
            log.warning("Turnstile: el formulario llegó sin token")
            return False
        data = {"secret": self._secret, "response": token}
        if ip:
            data["remoteip"] = ip
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                res = await c.post(self.URL, data=data)
            body = res.json()
        except (httpx.HTTPError, ValueError):
            log.warning("Turnstile: no se pudo contactar a Cloudflare")
            return False
        if not body.get("success"):
            log.warning(
                "Turnstile rechazó el token: %s (hostname=%s)",
                body.get("error-codes"),
                body.get("hostname"),
            )
        return bool(body.get("success"))


def _frase(texto: str) -> str:
    """Primera letra en mayúscula ("vendemos tortas" → "Vendemos tortas")."""
    t = (texto or "").strip()
    return t[:1].upper() + t[1:]


def _corta(texto: str, n: int) -> str:
    """Recorta en una palabra completa y agrega "…" si hizo falta."""
    if len(texto) <= n:
        return texto
    corte = texto[: n - 1].rsplit(" ", 1)[0].rstrip(" ,;:.-")
    return f"{corte}…"


def intent_key(oferta: str, objetivo_plan: str) -> str:
    base = f"{normalizar_oferta(oferta)}|{familia(objetivo_plan)}"
    return hashlib.sha256(base.encode()).hexdigest()[:24]


class LandingService:
    def __init__(
        self,
        landings: LandingRepository,
        plans: PlanRepository,
        creatives: CreativeRepository,
        ai: AiRepository,
        settings: Settings,
        publisher: LandingPublisherPort | None,
        agent: AgentRepository | None = None,
    ) -> None:
        self._l = landings
        self._plans = plans
        self._creatives = creatives
        self._ai = ai
        self._s = settings
        self._pub = publisher
        self._agent = agent

    def _url(self, slug: str) -> str:
        return f"{self._s.landing_base_url.rstrip('/')}/{slug}"

    async def _contenido(
        self, ctx: OrgContext, plan_id: UUID, c: PlanCreative | None, fam: str
    ) -> dict[str, Any]:
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        prop = await self._ai.latest_applied(ctx.org_id, plan_id) or await self._ai.latest_proposal(
            ctx.org_id, plan_id
        )
        canales = (prop.output if prop else {}).get("canales", [])
        fb = next((x for x in canales if x.get("tipo_canal") != "WHATSAPP"), None) or (
            canales[0] if canales else {}
        )
        textos = [t for x in canales for t in (x.get("textos") or [])]
        perfil = await self._agent.get_profile(ctx.org_id) if self._agent else None
        ubic = None
        puntos: list[str] = []
        if perfil:
            u = perfil.profile.ubicacion
            ubic = ", ".join(x for x in (u.distrito, u.ciudad) if x) or None
            if perfil.profile.diferenciadores:
                puntos.append(perfil.profile.diferenciadores)
        puntos += [t for t in textos[1:4] if t not in puntos]
        # Sin propuesta del agente: describir el negocio, nunca el nombre interno del plan.
        descripcion = plan.descripcion_negocio or (
            perfil.profile.descripcion if perfil and perfil.profile.descripcion else None
        )
        api = self._s.public_api_url.rstrip("/")
        return {
            "negocio": ctx.organization.name,
            "titular": _corta(
                _frase(fb.get("titular") or descripcion or ctx.organization.name), 80
            ),
            "texto": _corta(
                _frase(textos[0] if textos else descripcion or ctx.organization.name), 240
            ),
            "puntos": puntos[:3],
            "imagen_url": (c.image_public_url or c.image_url) if c else None,
            "whatsapp_url": whatsapp_link(ctx.organization.whatsapp_number),
            "formulario": fam == "LEADS" or not ctx.organization.whatsapp_number,
            "turnstile_site_key": self._s.turnstile_site_key,
            "ubicacion": ubic,
            "privacidad_url": f"{api}/privacidad" if api else None,
            "familia": fam,
        }

    async def ensure_for_plan(self, ctx: OrgContext, plan_id: UUID) -> LandingPage:
        """Crea o republica la landing de la intención del plan y la deja como destino."""
        if not self._s.landings_configured or self._pub is None:
            raise BusinessRuleError(
                "LANDINGS_NOT_CONFIGURED", "Las landings aún no están configuradas"
            )
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        if plan.es_demo:
            raise ValidationAppError("La campaña de demostración no publica landings")
        fam = familia(plan.objetivo)
        oferta = plan.descripcion_negocio or plan.nombre
        key = intent_key(oferta, plan.objetivo)
        landing = await self._l.by_intent(ctx.org_id, key)
        if landing is None:
            slug = f"{slugify(ctx.organization.name, 30)}-{fam.lower()}-{secrets.token_hex(2)}"
            landing = LandingPage(
                organization_id=ctx.org_id,
                intent_key=key,
                slug=slug,
                objetivo=fam,
                oferta=normalizar_oferta(oferta),
            )
        else:
            landing.version += 1
        c = await self._creatives.get(ctx.org_id, plan_id) or PlanCreative(
            plan_id=plan_id, organization_id=ctx.org_id, created_by=ctx.user_id
        )
        contenido = await self._contenido(ctx, plan_id, c, fam)
        contenido["form_action"] = (
            f"{self._s.public_api_url.rstrip('/')}{self._s.api_prefix}"
            f"/public/landings/{landing.slug}/leads"
        )
        landing.contenido = contenido
        try:
            await self._pub.put(
                f"landings/{landing.slug}/index.html",
                render_landing(contenido).encode(),
                "text/html; charset=utf-8",
            )
            landing.estado, landing.url, landing.last_error = (
                "PUBLISHED",
                self._url(landing.slug),
                None,
            )
        except StorageError as exc:
            landing.estado, landing.last_error = "FAILED", str(exc)[:500]
        await self._l.save(landing)
        if landing.estado == "PUBLISHED":
            c.destino_tipo, c.destino_url, c.landing_id = "LANDING", landing.url, landing.id
            await self._creatives.save(c)
        await self._l.commit()
        if landing.estado != "PUBLISHED":
            raise BusinessRuleError("LANDING_PUBLISH_FAILED", "No se pudo publicar la landing")
        return landing

    async def for_plan(self, ctx: OrgContext, plan_id: UUID) -> LandingPage | None:
        c = await self._creatives.get(ctx.org_id, plan_id)
        if c is None or c.landing_id is None:
            return None
        return await self._l.get(ctx.org_id, c.landing_id)


class LeadService:
    def __init__(
        self,
        landings: LandingRepository,
        plans: PlanRepository,
        turnstile: TurnstilePort | None,
    ) -> None:
        self._l = landings
        self._plans = plans
        self._ts = turnstile

    async def submit(self, slug: str, form: dict[str, str], ip: str | None) -> str:
        """Guarda el contacto y devuelve a dónde redirigir al visitante."""
        landing = await self._l.by_slug(slug)
        if landing is None or landing.estado != "PUBLISHED" or not landing.url:
            raise NotFoundError()
        nombre = (form.get("nombre") or "").strip()[:120]
        telefono = "".join(ch for ch in (form.get("telefono") or "") if ch.isdigit() or ch == "+")
        if not nombre or not 6 <= len(telefono) <= 20:
            log.info("lead rechazado en %s: datos incompletos", slug)
            return f"{landing.url}?error=datos#formulario"
        if self._ts is not None and not await self._ts.verify(
            form.get("cf-turnstile-response", ""), ip
        ):
            return f"{landing.url}?error=captcha#formulario"
        plan_id = None
        campaign = (form.get("utm_campaign") or "").strip()
        try:
            cand = UUID(campaign) if campaign else None
        except ValueError:
            cand = None
        if cand and await self._plans.get(landing.organization_id, cand):
            plan_id = cand
        await self._l.add_lead(
            Lead(
                organization_id=landing.organization_id,
                landing_id=landing.id,
                plan_id=plan_id,
                nombre=nombre,
                telefono=telefono,
                mensaje=(form.get("mensaje") or "").strip()[:500] or None,
                utm_source=(form.get("utm_source") or "")[:80] or None,
                utm_campaign=campaign[:80] or None,
                utm_content=(form.get("utm_content") or "")[:80] or None,
            )
        )
        await self._l.commit()
        return f"{landing.url}?gracias=1#gracias"
