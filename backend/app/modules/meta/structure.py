"""Estructura de la campaña para REVISAR: Campaña → Conjunto de anuncios → Anuncios.

Antes de lanzar se arma desde la propuesta aplicada (vista previa) con las MISMAS funciones
que usa el lanzamiento, así lo que se revisa es exactamente lo que recibirá Meta. Después de
lanzar se agregan los IDs y el estado real leído de Meta (si responde) y el enlace a Ads
Manager. Solo lectura.
"""

import logging
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from app.modules.ai.repository import AiRepository
from app.modules.creatives.repository import CreativeRepository
from app.modules.creatives.service import anuncios_desde_propuesta, whatsapp_link
from app.modules.meta.mapping import (
    PLACEMENTS,
    build_adset_params,
    build_campaign_params,
    with_utm,
)
from app.modules.meta.repository import MetaCampaignRepository
from app.modules.organizations.deps import OrgContext
from app.modules.plans.domain import Plan
from app.shared.types import CANAL_LEGADO, utcnow

log = logging.getLogger("adaptads.meta.structure")

OBJETIVO_TEXTO = {
    "OUTCOME_AWARENESS": "Reconocimiento (alcance)",
    "OUTCOME_TRAFFIC": "Tráfico (clics al enlace)",
    "OUTCOME_ENGAGEMENT": "Interacción (mensajes)",
    "OUTCOME_LEADS": "Clientes potenciales",
    "OUTCOME_SALES": "Ventas",
}
OPTIMIZACION_TEXTO = {
    "REACH": "Llegar a la mayor cantidad de personas",
    "LINK_CLICKS": "Conseguir clics en el enlace",
    "CONVERSATIONS": "Conseguir conversaciones",
}
POSICIONES = {
    ("facebook", "feed"): "Facebook · Feed",
    ("instagram", "stream"): "Instagram · Feed",
    ("instagram", "story"): "Instagram · Stories",
}
CTA_TEXTO = {
    "LEARN_MORE": "Más información",
    "SEND_MESSAGE": "Enviar mensaje",
    "CONTACT_US": "Contáctanos",
    "ORDER_NOW": "Pedir ahora",
    "SHOP_NOW": "Comprar",
    "WHATSAPP_MESSAGE": "Enviar WhatsApp",
}


class MetaStatusReadPort(Protocol):
    async def effective_statuses(self, ids: list[str]) -> dict[str, str]: ...


def _posiciones(tipo: str) -> list[str]:
    p = PLACEMENTS.get(tipo, {})
    out = []
    for plataforma in p.get("publisher_platforms", []):
        posiciones = p.get(f"{plataforma}_positions") or ["feed"]
        for pos in posiciones:
            out.append(POSICIONES.get((plataforma, pos), f"{plataforma.title()} · {pos}"))
    return out


def _audiencia(publico: dict[str, Any] | None, targeting: dict[str, Any]) -> dict[str, Any]:
    pub = publico or {}
    nombres = [u.get("name") for u in pub.get("meta_ubicaciones") or [] if u.get("name")]
    return {
        "ubicaciones": nombres or pub.get("ubicaciones") or [],
        "pais": (targeting.get("geo_locations") or {}).get("countries", [None])[0]
        if not nombres
        else None,
        "edad_min": targeting.get("age_min"),
        "edad_max": targeting.get("age_max"),
        "intereses": [i.get("name") for i in pub.get("meta_intereses") or [] if i.get("name")]
        or pub.get("intereses")
        or [],
        "audiencia_estimada": pub.get("audiencia_estimada"),
        "ampliacion_automatica": False,  # advantage_audience = 0: Meta no amplía el público
    }


class CampaignStructureService:
    def __init__(
        self,
        metas: MetaCampaignRepository,
        creatives: CreativeRepository,
        ai: AiRepository,
        *,
        page_id: str,
        ad_account: str,
        country: str,
        reader: MetaStatusReadPort | None = None,
    ) -> None:
        self._metas = metas
        self._creatives = creatives
        self._ai = ai
        self._page = page_id
        self._account = ad_account
        self._country = country
        self._reader = reader

    async def build(self, ctx: OrgContext, plan: Plan, now: datetime | None = None) -> dict:
        now = now or utcnow()
        prop = await self._ai.latest_applied(ctx.org_id, plan.id) or await self._ai.latest_proposal(
            ctx.org_id, plan.id
        )
        salida = prop.output if prop else {}
        publico = salida.get("publico")
        canales = [c for c in plan.channels if c.tipo_canal != CANAL_LEGADO]
        anuncios = anuncios_desde_propuesta(salida or None, [c.tipo_canal for c in canales])
        creativo = await self._creatives.get(ctx.org_id, plan.id)
        if creativo and creativo.destino_tipo in ("WEB", "LANDING"):
            destino = creativo.destino_url
        else:
            destino = whatsapp_link(ctx.organization.whatsapp_number)
        imagen = (creativo.image_public_url or creativo.image_url) if creativo else None
        filas = {r.channel_id: r for r in await self._metas.list_for_plan(plan.id)}

        avisos: list[str] = []
        if not prop:
            avisos.append("Aún no hay propuesta del agente: el público y los textos son genéricos.")
        if not (creativo and creativo.image_hash):
            avisos.append("Falta la foto de los anuncios.")
        if not destino:
            avisos.append("Falta el destino del clic (landing, web o WhatsApp).")
        if len(canales) < len(plan.channels):
            avisos.append("El canal WhatsApp antiguo no se publica (WhatsApp es el destino).")

        # Estado real en Meta (una sola consulta para todos los objetos).
        ids = [
            x
            for r in filas.values()
            for x in [r.meta_campaign_id, r.meta_adset_id, *[a.get("ad_id") for a in r.meta_ads]]
            if x
        ]
        estados: dict[str, str] = {}
        if ids and self._reader is not None:
            try:
                estados = await self._reader.effective_statuses(ids)
            except Exception as exc:  # noqa: BLE001 — la vista sigue con el estado guardado
                log.warning("no se pudo leer el estado en Meta: %s", exc)

        campanas = []
        for ch in canales:
            fila = filas.get(ch.id)
            camp = build_campaign_params(plan, ch)
            adset = build_adset_params(
                plan,
                ch,
                (fila.meta_campaign_id if fila else None) or "",
                page_id=self._page,
                country=self._country,
                now=now,
                publico=publico,
            )
            diario = "daily_budget" in adset
            por_variante = {a.get("variante"): a for a in (fila.meta_ads if fila else [])}
            camp_id = fila.meta_campaign_id if fila else None
            adset_id = fila.meta_adset_id if fila else None
            campanas.append(
                {
                    "tipo_canal": ch.tipo_canal,
                    "nombre": camp["name"],
                    "objetivo_meta": camp["objective"],
                    "objetivo_texto": OBJETIVO_TEXTO.get(camp["objective"], camp["objective"]),
                    "meta_id": camp_id,
                    "estado": estados.get(camp_id or "") or (fila.status if fila else "BORRADOR"),
                    "error": fila.last_error if fila else None,
                    "conjunto": {
                        "nombre": adset["name"],
                        "meta_id": adset_id,
                        "estado": estados.get(adset_id or "")
                        or (fila.status if fila and adset_id else "BORRADOR"),
                        "presupuesto": {
                            "tipo": "DIARIO" if diario else "TOTAL",
                            "monto": Decimal(adset.get("daily_budget") or adset["lifetime_budget"])
                            / 100,
                            "moneda": plan.moneda,
                        },
                        "inicio": adset["start_time"],
                        "fin": adset["end_time"],
                        "optimizacion": adset["optimization_goal"],
                        "optimizacion_texto": OPTIMIZACION_TEXTO.get(
                            adset["optimization_goal"], adset["optimization_goal"]
                        ),
                        "cobro": "Por impresiones (puja de menor costo, sin tope por resultado)",
                        "audiencia": _audiencia(publico, adset["targeting"]),
                        "ubicaciones_anuncio": _posiciones(ch.tipo_canal),
                    },
                    "anuncios": [
                        {
                            "variante": a.variante,
                            "meta_id": (por_variante.get(a.variante) or {}).get("ad_id"),
                            "estado": estados.get(
                                (por_variante.get(a.variante) or {}).get("ad_id") or ""
                            )
                            or (
                                "PAUSADO"
                                if (por_variante.get(a.variante) or {}).get("pausado")
                                else (
                                    fila.status
                                    if fila and (por_variante.get(a.variante) or {}).get("ad_id")
                                    else "BORRADOR"
                                )
                            ),
                            "texto": a.texto,
                            "titular": a.titular,
                            "descripcion": a.descripcion,
                            "cta": a.cta,
                            "cta_texto": CTA_TEXTO.get(a.cta, a.cta),
                            "destino": with_utm(destino, plan, ch, a.variante) if destino else None,
                            "imagen_url": imagen,
                        }
                        for a in anuncios
                        if a.tipo_canal == ch.tipo_canal
                    ],
                }
            )
        lanzado = any(c["meta_id"] for c in campanas)
        cuenta = self._account.removeprefix("act_")
        primera = next((c["meta_id"] for c in campanas if c["meta_id"]), None)
        return {
            "lanzado": lanzado,
            "simulado": plan.es_demo,
            "ads_manager_url": (
                f"https://adsmanager.facebook.com/adsmanager/manage/campaigns?act={cuenta}"
                + (f"&selected_campaign_ids={primera}" if primera else "")
            )
            if lanzado and cuenta
            else None,
            "avisos": avisos,
            "campanas": campanas,
        }
