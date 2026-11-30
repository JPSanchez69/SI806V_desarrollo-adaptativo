"""Traducción plan/canal → parámetros de la Marketing API (funciones puras, testeables).

Decisión v1: una campaña de Meta POR CANAL (cada canal puede necesitar un objetivo ODAX
distinto: WhatsApp usa OUTCOME_ENGAGEMENT con destino WHATSAPP). Todo se crea en PAUSED.

Simplificación documentada: LEADS y CONVERSIONES en Facebook/Instagram se mapean a
OUTCOME_TRAFFIC (clics al enlace) hasta tener landing + pixel / formularios instantáneos.
"""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.modules.plans.domain import Channel, Plan

CAMPAIGN_OBJECTIVE = {
    ("FACEBOOK", "ALCANCE"): "OUTCOME_AWARENESS",
    ("INSTAGRAM", "ALCANCE"): "OUTCOME_AWARENESS",
    ("WHATSAPP", None): "OUTCOME_ENGAGEMENT",
}
DEFAULT_OBJECTIVE = "OUTCOME_TRAFFIC"

OPTIMIZATION_GOAL = {
    "OUTCOME_AWARENESS": "REACH",
    "OUTCOME_TRAFFIC": "LINK_CLICKS",
    "OUTCOME_ENGAGEMENT": "CONVERSATIONS",
}

PLACEMENTS: dict[str, dict[str, Any]] = {
    "FACEBOOK": {"publisher_platforms": ["facebook"], "facebook_positions": ["feed"]},
    "INSTAGRAM": {
        "publisher_platforms": ["instagram"],
        "instagram_positions": ["stream", "story"],
    },
    "WHATSAPP": {"publisher_platforms": ["facebook", "instagram"]},
}


def campaign_objective(channel: Channel) -> str:
    if channel.tipo_canal == "WHATSAPP":
        return CAMPAIGN_OBJECTIVE[("WHATSAPP", None)]
    return CAMPAIGN_OBJECTIVE.get((channel.tipo_canal, channel.objetivo), DEFAULT_OBJECTIVE)


def to_minor_units(amount: Decimal) -> int:
    """Meta expresa presupuestos en la unidad mínima de la moneda (céntimos)."""
    return int((amount * 100).to_integral_value())


def schedule(plan: Plan, now: datetime) -> tuple[datetime, datetime]:
    """Inicio no puede estar en el pasado; fin al final del día de fecha_fin (UTC-5 Lima)."""
    lima = timedelta(hours=-5)
    start = datetime.combine(plan.fecha_inicio, time(0, 0)) - lima
    end = datetime.combine(plan.fecha_fin, time(23, 59)) - lima
    start = max(start.replace(tzinfo=UTC), now + timedelta(minutes=15))
    end = max(end.replace(tzinfo=UTC), start + timedelta(days=1))
    return start, end


def campaign_name(plan: Plan, channel: Channel) -> str:
    return f"AdaptAds · {plan.nombre} · {channel.tipo_canal}"[:200]


def build_campaign_params(plan: Plan, channel: Channel) -> dict[str, Any]:
    return {
        "name": campaign_name(plan, channel),
        "objective": campaign_objective(channel),
        "status": "PAUSED",
        "buying_type": "AUCTION",
        "special_ad_categories": [],
        # Presupuesto a nivel ad set (lo decide nuestro optimizador) → obligatorio en v2x.
        "is_adset_budget_sharing_enabled": False,
    }


_GEO_FIELD = {
    "city": "cities",
    "subcity": "subcities",
    "neighborhood": "neighborhoods",
    "region": "regions",
}


def targeting_meta(
    ubicaciones: list[dict[str, Any]],
    intereses: list[dict[str, Any]],
    edad_min: int,
    edad_max: int,
) -> dict[str, Any]:
    """Público (claves de Meta) → targeting_spec. Lo usan el agente (estimación) y el ad set."""
    geo: dict[str, list[dict[str, str]]] = {}
    for u in ubicaciones:
        geo.setdefault(_GEO_FIELD.get(u.get("tipo", ""), "cities"), []).append({"key": u["key"]})
    spec: dict[str, Any] = {
        "geo_locations": geo,
        "age_min": edad_min,
        "age_max": edad_max,
        "targeting_automation": {"advantage_audience": 0},
    }
    if intereses:
        spec["flexible_spec"] = [
            {"interests": [{"id": i["id"], "name": i["name"]} for i in intereses]}
        ]
    return spec


def targeting_for(publico: dict[str, Any] | None, country: str) -> dict[str, Any]:
    """Público de la propuesta aplicada; si no tiene ubicaciones de Meta, el país completo."""
    if publico and publico.get("meta_ubicaciones"):
        return targeting_meta(
            publico["meta_ubicaciones"],
            publico.get("meta_intereses") or [],
            int(publico.get("edad_min", 18)),
            int(publico.get("edad_max", 65)),
        )
    return {
        "geo_locations": {"countries": [country]},
        "age_min": int((publico or {}).get("edad_min", 18)),
        "age_max": int((publico or {}).get("edad_max", 65)),
        "targeting_automation": {"advantage_audience": 0},
    }


def build_adset_params(
    plan: Plan,
    channel: Channel,
    campaign_id: str,
    *,
    page_id: str,
    country: str,
    now: datetime,
    publico: dict[str, Any] | None = None,
) -> dict[str, Any]:
    objective = campaign_objective(channel)
    start, end = schedule(plan, now)
    params: dict[str, Any] = {
        "name": f"{campaign_name(plan, channel)} · ad set"[:200],
        "campaign_id": campaign_id,
        "status": "PAUSED",
        "billing_event": "IMPRESSIONS",
        "optimization_goal": OPTIMIZATION_GOAL[objective],
        "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "targeting": {**targeting_for(publico, country), **PLACEMENTS[channel.tipo_canal]},
    }
    amount = to_minor_units(channel.presupuesto_asignado)
    if channel.budget_type == "DAILY":
        params["daily_budget"] = amount
    else:
        params["lifetime_budget"] = amount
    if channel.tipo_canal == "WHATSAPP":
        params["destination_type"] = "WHATSAPP"
        params["promoted_object"] = {"page_id": page_id}
    return params


def cta_spec(cta: str, link: str) -> dict[str, Any]:
    if cta == "WHATSAPP_MESSAGE":
        return {"type": "WHATSAPP_MESSAGE", "value": {"app_destination": "WHATSAPP"}}
    return {"type": cta, "value": {"link": link}}


def with_utm(link: str, plan: Plan, channel: Channel, variante: int) -> str:
    """Etiqueta el clic de cada anuncio para atribuir visitas y contactos de la landing.
    Los enlaces de WhatsApp no se tocan."""
    parts = urlsplit(link)
    if not parts.scheme.startswith("http") or parts.netloc.endswith("wa.me"):
        return link
    query = dict(parse_qsl(parts.query))
    query.update(
        utm_source="meta",
        utm_medium="paid",
        utm_campaign=str(plan.id),
        utm_content=f"{channel.tipo_canal}-v{variante}",
    )
    return urlunsplit(parts._replace(query=urlencode(query)))


def build_creative_params(
    plan: Plan,
    channel: Channel,
    anuncio: dict[str, Any],
    *,
    page_id: str,
    image_hash: str,
    link: str,
) -> dict[str, Any]:
    """Una variante de texto → un creativo (imagen + texto + titular + CTA)."""
    link = with_utm(link, plan, channel, int(anuncio["variante"]))
    return {
        "name": f"{campaign_name(plan, channel)} · v{anuncio['variante']}"[:200],
        "object_story_spec": {
            "page_id": page_id,
            "link_data": {
                "image_hash": image_hash,
                "link": link,
                "message": anuncio["texto"],
                "name": anuncio.get("titular") or plan.nombre[:40],
                # Línea bajo el titular (opcional): complementa el titular.
                **({"description": anuncio["descripcion"]} if anuncio.get("descripcion") else {}),
                "call_to_action": cta_spec(anuncio.get("cta") or "LEARN_MORE", link),
            },
        },
    }


def build_ad_params(
    plan: Plan, channel: Channel, variante: int, adset_id: str, creative_id: str
) -> dict[str, Any]:
    return {
        "name": f"{campaign_name(plan, channel)} · anuncio v{variante}"[:200],
        "adset_id": adset_id,
        "creative": {"creative_id": creative_id},
        "status": "PAUSED",
    }
