"""Simulador de métricas — SOLO para la campaña de demostración (plan.es_demo).

Genera días de métricas sintéticas reproducibles (semilla fija) y los pasa por EL MISMO
ciclo adaptativo que usan las campañas reales (`engine.ciclo`). Nunca llama a Meta.

Supuestos (documentados para la sustentación):
- CPM referencial por canal (engine de optimización v1) con ruido diario de ±15 %.
- Cada anuncio tiene una tasa de resultado "verdadera" que el agente no conoce.
- La variante 1 de Instagram se fatiga desde el día 8 (su CTR y su tasa caen 12 % por día),
  para que se vea cómo el agente detecta la fatiga y la pausa.
"""

import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.modules.adaptive.engine import (
    CENT,
    ChannelState,
    CycleResult,
    InsightRow,
    aprendizaje,
    ciclo,
)
from app.modules.optimization.engine import CPM_PEN

SEED = 2026
DIAS_SIMULADOS = 14
DIAS_ENTRE_CICLOS = 3

# Tasa "verdadera" de resultado por impresión y CTR por (canal, variante).
TASAS: dict[tuple[str, int], tuple[float, float]] = {
    ("FACEBOOK", 1): (0.0042, 0.016),
    ("FACEBOOK", 2): (0.0024, 0.011),
    ("INSTAGRAM", 1): (0.0036, 0.019),
    ("INSTAGRAM", 2): (0.0021, 0.012),
}
FATIGA = {("INSTAGRAM", 1): (8, 0.12)}  # (día desde el que cae, caída diaria)


@dataclass
class DemoRun:
    rows: list[InsightRow] = field(default_factory=list)
    ciclos: list[tuple[date, CycleResult]] = field(default_factory=list)
    aprendizaje: dict = field(default_factory=dict)
    totales_finales: dict[str, Decimal] = field(default_factory=dict)


def _poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    if lam > 30:  # aproximación normal
        return max(0, round(rng.gauss(lam, lam**0.5)))
    k, p, limit = 0, 1.0, pow(2.718281828459045, -lam)
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def _dia(
    rng: random.Random,
    canales: list[ChannelState],
    restante_dia: dict[str, Decimal],
    d: int,
    fecha: date,
) -> list[InsightRow]:
    rows = []
    for ch in canales:
        activas = sorted(ch.variantes_activas)
        if not activas:
            continue
        por_var = restante_dia[ch.tipo_canal] / len(activas)
        for v in activas:
            tasa, ctr = TASAS.get((ch.tipo_canal, v), (0.002, 0.01))
            inicio, caida = FATIGA.get((ch.tipo_canal, v), (10**6, 0.0))
            if d >= inicio:
                factor = (1 - caida) ** (d - inicio + 1)
                tasa, ctr = tasa * factor, ctr * factor
            cpm = float(CPM_PEN.get(ch.tipo_canal, Decimal("10"))) * rng.uniform(0.85, 1.15)
            gasto = por_var.quantize(CENT)
            imp = int(float(gasto) / cpm * 1000)
            rows.append(
                InsightRow(
                    tipo_canal=ch.tipo_canal,
                    variante=v,
                    fecha=fecha,
                    impresiones=imp,
                    alcance=int(imp / 1.6),
                    clics=_poisson(rng, imp * ctr),
                    gasto=gasto,
                    resultados=_poisson(rng, imp * tasa),
                )
            )
    return rows


def simular(
    *,
    canales: list[ChannelState],
    total: Decimal,
    moneda: str,
    inicio: date,
    fin: date,
    textos: dict[tuple[str, int], str] | None = None,
) -> DemoRun:
    """Reproduce DIAS_SIMULADOS días: métricas → ciclo cada 3 días → nueva distribución."""
    rng = random.Random(SEED)  # noqa: S311 — simulación, no criptografía
    run = DemoRun()
    totales = {c.tipo_canal: c.total for c in canales}
    for d in range(1, DIAS_SIMULADOS + 1):
        fecha = inicio + timedelta(days=d - 1)
        dias_rest = max((fin - fecha).days + 1, 1)
        gastado = {
            k: sum((r.gasto for r in run.rows if r.tipo_canal == k), Decimal("0")) for k in totales
        }
        hoy = {k: max(totales[k] - gastado[k], Decimal("0")) / dias_rest for k in totales}
        run.rows += _dia(rng, canales, hoy, d, fecha)
        if d % DIAS_ENTRE_CICLOS == 0:
            for c in canales:
                c.total = totales[c.tipo_canal]
            res = ciclo(
                canales=canales,
                rows=run.rows,
                total=total,
                moneda=moneda,
                hoy=fecha,
                fecha_fin=fin,
                seed=SEED + d,
            )
            if res.nuevos_totales:
                totales = dict(res.nuevos_totales)
            run.ciclos.append((fecha, res))
    run.aprendizaje = aprendizaje(run.rows, textos or {})
    run.totales_finales = totales
    return run
