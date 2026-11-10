"""Traducción plan/canal → parámetros de la Marketing API (funciones puras, testeables).

Decisión v1: una campaña de Meta POR CANAL (cada canal puede necesitar un objetivo ODAX
distinto: WhatsApp usa OUTCOME_ENGAGEMENT con destino WHATSAPP). Todo se crea en PAUSED.

Simplificación documentada: LEADS y CONVERSIONES en Facebook/Instagram se mapean a
OUTCOME_TRAFFIC (clics al enlace) hasta tener landing + pixel / formularios instantáneos.
"""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any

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


def build_adset_params(
    plan: Plan,
    channel: Channel,
    campaign_id: str,
    *,
    page_id: str,
    country: str,
    now: datetime,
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
        "targeting": {
            "geo_locations": {"countries": [country]},
            "age_min": 18,
            "age_max": 65,
            "targeting_automation": {"advantage_audience": 0},
            **PLACEMENTS[channel.tipo_canal],
        },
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
