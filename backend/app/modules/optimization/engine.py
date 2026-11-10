"""Optimizador de presupuesto v1 (reglas): arranque en frío sin métricas reales.

Distribuye el presupuesto total entre los canales configurados según:
  peso del rubro (industries.default_weights) × afinidad del canal con su objetivo,
respetando un mínimo diario por canal (Meta rechaza presupuestos muy bajos) y
garantizando Σ asignado == presupuesto_total exacto a 2 decimales.

La v2 (semana 3) reemplaza los pesos fijos por un bandit alimentado con ad_insights.
Función pura: sin I/O, fácil de probar y de explicar en la sustentación.
"""

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import Any

from app.core.errors import BusinessRuleError

ALGORITHM = "reglas_v1"
CENT = Decimal("0.01")

DEFAULT_WEIGHTS = {"FACEBOOK": 0.40, "INSTAGRAM": 0.40, "WHATSAPP": 0.20}

# Afinidad canal ↔ objetivo (supuestos de negocio documentados; ajustables).
OBJECTIVE_AFFINITY: dict[str, dict[str, Decimal]] = {
    "TRAFICO": {
        "FACEBOOK": Decimal("1.10"),
        "INSTAGRAM": Decimal("1.10"),
        "WHATSAPP": Decimal("0.70"),
    },
    "LEADS": {
        "FACEBOOK": Decimal("1.00"),
        "INSTAGRAM": Decimal("1.00"),
        "WHATSAPP": Decimal("1.30"),
    },
    "CONVERSIONES": {
        "FACEBOOK": Decimal("1.15"),
        "INSTAGRAM": Decimal("1.00"),
        "WHATSAPP": Decimal("1.10"),
    },
    "ALCANCE": {
        "FACEBOOK": Decimal("1.20"),
        "INSTAGRAM": Decimal("1.10"),
        "WHATSAPP": Decimal("0.60"),
    },
}

# Mínimo diario por canal, por moneda (referencial; Meta lo valida al crear el ad set).
MIN_DAILY: dict[str, Decimal] = {"PEN": Decimal("5.00"), "USD": Decimal("1.50")}

# CPM referencial en PEN para estimar alcance (heurística, no dato de Meta).
CPM_PEN: dict[str, Decimal] = {
    "FACEBOOK": Decimal("9.00"),
    "INSTAGRAM": Decimal("11.00"),
    "WHATSAPP": Decimal("14.00"),
}
TO_PEN: dict[str, Decimal] = {"PEN": Decimal("1"), "USD": Decimal("3.75")}
AVG_FREQUENCY = Decimal("1.8")


@dataclass(frozen=True)
class ChannelInput:
    tipo_canal: str
    objetivo: str
    actual: Decimal


@dataclass(frozen=True)
class Allocation:
    tipo_canal: str
    objetivo: str
    antes: Decimal
    despues: Decimal
    porcentaje: float
    alcance_estimado: int | None


@dataclass(frozen=True)
class OptimizationResult:
    algorithm: str
    allocations: list[Allocation]
    explanation: str
    inputs: dict[str, Any]

    def output_json(self) -> dict[str, Any]:
        return {
            "asignaciones": [
                {
                    "tipo_canal": a.tipo_canal,
                    "objetivo": a.objetivo,
                    "antes": str(a.antes),
                    "despues": str(a.despues),
                    "porcentaje": a.porcentaje,
                    "alcance_estimado": a.alcance_estimado,
                }
                for a in self.allocations
            ]
        }


def estimate_reach(amount: Decimal, tipo_canal: str, moneda: str) -> int | None:
    fx = TO_PEN.get(moneda)
    cpm = CPM_PEN.get(tipo_canal)
    if fx is None or cpm is None or amount <= 0:
        return None
    impressions = amount * fx / cpm * 1000
    return int(impressions / AVG_FREQUENCY)


def _water_fill(total: Decimal, shares: dict[str, Decimal], minimum: Decimal) -> dict[str, Decimal]:
    """Reparte proporcional; los canales bajo el mínimo se fijan en él y se redistribuye."""
    fixed: dict[str, Decimal] = {}
    free = dict(shares)
    remaining = total
    while free:
        weight_sum = sum(free.values())
        alloc = {k: remaining * w / weight_sum for k, w in free.items()}
        below = [k for k, v in alloc.items() if v < minimum]
        if not below:
            return {**fixed, **alloc}
        for k in below:
            fixed[k] = minimum
            remaining -= minimum
            del free[k]
    return fixed


def optimize_rules_v1(
    *,
    total: Decimal,
    moneda: str,
    dias: int,
    channels: list[ChannelInput],
    industry_code: str | None,
    industry_weights: dict[str, float] | None,
) -> OptimizationResult:
    if not channels:
        raise BusinessRuleError("NO_CHANNELS", "El plan no tiene canales configurados")

    weights = industry_weights or DEFAULT_WEIGHTS
    raw: dict[str, Decimal] = {}
    for ch in channels:
        base = Decimal(str(weights.get(ch.tipo_canal, 0.0))) or Decimal("0.05")
        affinity = OBJECTIVE_AFFINITY.get(ch.objetivo, {}).get(ch.tipo_canal, Decimal("1"))
        raw[ch.tipo_canal] = base * affinity
    raw_sum = sum(raw.values())
    shares = {k: v / raw_sum for k, v in raw.items()}

    min_daily = MIN_DAILY.get(moneda, Decimal("0"))
    minimum = (min_daily * dias).quantize(CENT)
    if minimum * len(channels) > total:
        raise BusinessRuleError(
            "INSUFFICIENT_BUDGET",
            f"Se necesitan al menos {minimum * len(channels)} {moneda} "
            f"({min_daily}/día × {dias} días × {len(channels)} canales)",
        )

    exact = _water_fill(total, shares, minimum)
    rounded = {k: v.quantize(CENT, rounding=ROUND_DOWN) for k, v in exact.items()}
    residual = total - sum(rounded.values())
    top = max(shares, key=lambda k: shares[k])
    rounded[top] += residual  # Σ == total exacto

    allocations = [
        Allocation(
            tipo_canal=ch.tipo_canal,
            objetivo=ch.objetivo,
            antes=ch.actual,
            despues=rounded[ch.tipo_canal],
            porcentaje=round(float(rounded[ch.tipo_canal] / total * 100), 1),
            alcance_estimado=estimate_reach(rounded[ch.tipo_canal], ch.tipo_canal, moneda),
        )
        for ch in channels
    ]
    allocations.sort(key=lambda a: a.despues, reverse=True)

    lead = allocations[0]
    detail = ", ".join(f"{a.tipo_canal} {a.porcentaje}%" for a in allocations)
    explanation = (
        f"Distribución inicial por reglas para el rubro '{industry_code or 'generica'}': {detail}. "
        f"{lead.tipo_canal} recibe más por su peso en el rubro y su afinidad con el objetivo "
        f"{lead.objetivo}. Cada canal conserva al menos {minimum} {moneda} "
        f"({min_daily}/día × {dias} días). El alcance es una estimación con CPM referencial; "
        f"se recalibrará con métricas reales de Meta."
    )
    inputs = {
        "total": str(total),
        "moneda": moneda,
        "dias": dias,
        "industria": industry_code,
        "pesos": {k: float(v) for k, v in weights.items()},
        "canales": [
            {"tipo_canal": c.tipo_canal, "objetivo": c.objetivo, "actual": str(c.actual)}
            for c in channels
        ],
    }
    return OptimizationResult(ALGORITHM, allocations, explanation, inputs)
