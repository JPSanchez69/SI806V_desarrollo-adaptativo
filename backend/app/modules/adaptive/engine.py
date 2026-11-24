"""Optimizador v2 (bandit), detección de fatiga y predicción. Núcleo PURO del ciclo adaptativo.

Lo usan igual las campañas reales (métricas de Meta) y la campaña de demostración (métricas
simuladas): la única diferencia es de dónde vienen las filas de entrada.

- Thompson Sampling: cada canal y cada variante es un "brazo". La tasa de resultado por
  impresión sigue una Beta(1 + resultados, 1 + impresiones − resultados). Se muestrea muchas
  veces y se cuenta con qué probabilidad cada brazo es el mejor en resultados por sol.
- Redistribución: el presupuesto RESTANTE se reparte en proporción a esa probabilidad (con una
  parte fija de exploración), respetando el mínimo diario de Meta por canal y Σ == restante.
- Variantes: se pausa la que casi seguro es peor (o la que muestra fatiga), nunca la última.
- Predicción: resultados por sol observados × presupuesto restante, con intervalo por bootstrap.
"""

import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any

from app.modules.optimization.engine import MIN_DAILY, _water_fill

ALGORITHM = "thompson_v2"
CENT = Decimal("0.01")

DRAWS = 2000  # muestras de Thompson
EXPLORACION = Decimal("0.20")  # parte del restante que se reparte igual entre canales
MIN_IMP_CANAL = 1000  # sin esto no se redistribuye
MIN_IMP_VARIANTE = 4000  # sin esto no se pausa una variante por bajo rendimiento
P_PAUSA = 0.05  # P(ser la mejor) por debajo de esto → pausar variante
FATIGA_CAIDA = 0.30  # CTR de los últimos 3 días cae > 30 % vs los 3 anteriores
FATIGA_MIN_IMP = 800
FATIGA_MIN_CLICS = 20  # clics previos mínimos para que la caída no sea ruido
CAMBIO_MIN = Decimal("0.05")  # cambios menores al 5 % del restante no valen la pena


@dataclass(frozen=True)
class InsightRow:
    tipo_canal: str
    variante: int
    fecha: date
    impresiones: int
    clics: int
    gasto: Decimal
    resultados: int
    alcance: int = 0


@dataclass
class ChannelState:
    tipo_canal: str
    total: Decimal  # presupuesto del canal para todo el plan
    variantes_activas: set[int] = field(default_factory=set)


@dataclass
class Decision:
    tipo: str  # REDISTRIBUIR | MANTENER | PAUSAR_VARIANTE | PREDICCION | APRENDIZAJE
    motivo: str
    detalle: dict[str, Any] = field(default_factory=dict)


@dataclass
class CycleResult:
    decisiones: list[Decision]
    nuevos_totales: dict[str, Decimal] | None  # presupuesto total por canal si se redistribuye
    pausar: list[tuple[str, int]]
    prediccion: dict[str, Any] | None


@dataclass
class _Agg:
    impresiones: int = 0
    clics: int = 0
    resultados: int = 0
    gasto: Decimal = Decimal("0")

    def add(self, r: InsightRow) -> None:
        self.impresiones += r.impresiones
        self.clics += r.clics
        self.resultados += r.resultados
        self.gasto += r.gasto

    @property
    def por_sol(self) -> float:
        return self.resultados / float(self.gasto) if self.gasto > 0 else 0.0


def _money(x: Decimal, moneda: str) -> str:
    return f"{'S/' if moneda == 'PEN' else moneda} {x.quantize(CENT)}"


def prob_mejor(stats: dict[Any, _Agg], rng: random.Random, draws: int = DRAWS) -> dict[Any, float]:
    """P(cada brazo es el mejor en resultados por sol) por Thompson Sampling."""
    keys = [k for k, a in stats.items() if a.impresiones > 0 and a.gasto > 0]
    if not keys:
        return {}
    wins = dict.fromkeys(keys, 0)
    for _ in range(draws):
        best, best_v = None, -1.0
        for k in keys:
            a = stats[k]
            tasa = rng.betavariate(1 + a.resultados, 1 + max(a.impresiones - a.resultados, 0))
            v = tasa * a.impresiones / float(a.gasto)  # resultados esperados por sol
            if v > best_v:
                best, best_v = k, v
        wins[best] += 1
    return {k: wins[k] / draws for k in keys}


def detectar_fatiga(rows: list[InsightRow], hoy: date) -> bool:
    """CTR de los últimos 3 días vs los 3 anteriores."""
    recientes = [r for r in rows if hoy - timedelta(days=2) <= r.fecha <= hoy]
    previos = [r for r in rows if hoy - timedelta(days=5) <= r.fecha <= hoy - timedelta(days=3)]
    imp_r, imp_p = sum(r.impresiones for r in recientes), sum(r.impresiones for r in previos)
    if imp_r < FATIGA_MIN_IMP or imp_p < FATIGA_MIN_IMP:
        return False
    clics_p = sum(r.clics for r in previos)
    if clics_p < FATIGA_MIN_CLICS:
        return False
    ctr_r = sum(r.clics for r in recientes) / imp_r
    ctr_p = clics_p / imp_p
    return ctr_p > 0 and ctr_r < ctr_p * (1 - FATIGA_CAIDA)


def predecir(
    rows: list[InsightRow], restante: Decimal, rng: random.Random, n: int = 500
) -> dict[str, Any] | None:
    """Resultados al cierre = acumulados + (resultados por sol) × presupuesto restante."""
    por_dia: dict[date, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        por_dia[r.fecha][0] += r.resultados
        por_dia[r.fecha][1] += float(r.gasto)
    dias = sorted(por_dia)[-7:]  # la última semana pesa más que el arranque
    if not dias or sum(por_dia[d][1] for d in dias) <= 0:
        return None
    acumulado = sum(r.resultados for r in rows)
    gasto = sum((r.gasto for r in rows), Decimal("0"))
    rest = float(max(restante, Decimal("0")))

    def rps(muestra: list[date]) -> float:
        g = sum(por_dia[d][1] for d in muestra)
        return sum(por_dia[d][0] for d in muestra) / g if g > 0 else 0.0

    sims = sorted(acumulado + rps([rng.choice(dias) for _ in dias]) * rest for _ in range(n))
    return {
        "resultados_acumulados": acumulado,
        "gasto_acumulado": str(gasto.quantize(CENT)),
        "resultados_esperados": round(acumulado + rps(dias) * rest),
        "rango": [round(sims[int(n * 0.1)]), round(sims[int(n * 0.9) - 1])],
        "costo_por_resultado": str((gasto / acumulado).quantize(CENT)) if acumulado else None,
        "presupuesto_restante": str(restante.quantize(CENT)),
    }


def ciclo(
    *,
    canales: list[ChannelState],
    rows: list[InsightRow],
    total: Decimal,
    moneda: str,
    hoy: date,
    fecha_fin: date,
    seed: int = 7,
) -> CycleResult:
    """Un ciclo del agente: pausar variantes, redistribuir el restante y predecir."""
    rng = random.Random(seed)  # noqa: S311 — muestreo estadístico, no criptografía
    decisiones: list[Decision] = []
    pausar: list[tuple[str, int]] = []
    por_canal: dict[str, _Agg] = defaultdict(_Agg)
    por_var: dict[tuple[str, int], _Agg] = defaultdict(_Agg)
    filas_var: dict[tuple[str, int], list[InsightRow]] = defaultdict(list)
    for r in rows:
        por_canal[r.tipo_canal].add(r)
        por_var[(r.tipo_canal, r.variante)].add(r)
        filas_var[(r.tipo_canal, r.variante)].append(r)

    # 1) Variantes: fatiga o casi seguro peores (dentro de cada canal).
    for ch in canales:
        activas = sorted(ch.variantes_activas)
        if len(activas) < 2:
            continue
        stats = {v: por_var[(ch.tipo_canal, v)] for v in activas}
        pm = prob_mejor(stats, rng)
        for v in activas:
            if len(ch.variantes_activas) < 2:
                break  # nunca dejar el canal sin anuncios
            a = stats[v]
            if detectar_fatiga(filas_var[(ch.tipo_canal, v)], hoy):
                motivo = (
                    f"{ch.tipo_canal} variante {v}: su CTR de los últimos 3 días cayó más de "
                    f"{int(FATIGA_CAIDA * 100)} % frente a los 3 anteriores (fatiga del anuncio)."
                )
            elif a.impresiones >= MIN_IMP_VARIANTE and pm.get(v, 1.0) < P_PAUSA:
                motivo = (
                    f"{ch.tipo_canal} variante {v}: {a.por_sol:.2f} resultados por sol y solo "
                    f"{pm.get(v, 0) * 100:.0f} % de probabilidad de ser la mejor del canal."
                )
            else:
                continue
            ch.variantes_activas.discard(v)
            pausar.append((ch.tipo_canal, v))
            decisiones.append(
                Decision(
                    "PAUSAR_VARIANTE",
                    motivo,
                    {"tipo_canal": ch.tipo_canal, "variante": v, "prob_mejor": pm.get(v)},
                )
            )

    # 2) Redistribuir el presupuesto restante entre canales.
    gastado = {c.tipo_canal: por_canal[c.tipo_canal].gasto for c in canales}
    restante = total - sum(gastado.values(), Decimal("0"))
    dias_rest = max((fecha_fin - hoy).days, 1)  # hoy ya se está gastando
    nuevos: dict[str, Decimal] | None = None
    con_datos = [c for c in canales if por_canal[c.tipo_canal].impresiones >= MIN_IMP_CANAL]
    if len(canales) < 2:
        pass
    elif restante <= 0:
        decisiones.append(Decision("MANTENER", "El presupuesto del plan ya se gastó."))
    elif len(con_datos) < len(canales):
        decisiones.append(
            Decision(
                "MANTENER",
                f"Aún no hay datos suficientes (mínimo {MIN_IMP_CANAL} impresiones por canal) "
                "para mover presupuesto con confianza.",
            )
        )
    else:
        pm = prob_mejor({c.tipo_canal: por_canal[c.tipo_canal] for c in canales}, rng)
        n = Decimal(len(canales))
        shares = {
            c.tipo_canal: EXPLORACION / n
            + (1 - EXPLORACION) * Decimal(str(pm.get(c.tipo_canal, 0)))
            for c in canales
        }
        minimo = min(MIN_DAILY.get(moneda, Decimal("0")) * dias_rest, restante / n)
        exact = _water_fill(restante, shares, minimo)
        nuevo_rest = {k: v.quantize(CENT, rounding=ROUND_DOWN) for k, v in exact.items()}
        top = max(shares, key=lambda k: shares[k])
        nuevo_rest[top] += restante - sum(nuevo_rest.values())
        actual_rest = {c.tipo_canal: c.total - gastado[c.tipo_canal] for c in canales}
        mayor_cambio = max(abs(nuevo_rest[k] - actual_rest[k]) for k in nuevo_rest)
        lider = max(pm, key=lambda k: pm[k])
        resumen_rps = ", ".join(
            f"{c.tipo_canal} {por_canal[c.tipo_canal].por_sol:.2f}" for c in canales
        )
        detalle = {
            "prob_mejor": {k: round(v, 3) for k, v in pm.items()},
            "resultados_por_sol": {
                c.tipo_canal: round(por_canal[c.tipo_canal].por_sol, 3) for c in canales
            },
            "antes": {k: str(v) for k, v in actual_rest.items()},
            "despues": {k: str(v) for k, v in nuevo_rest.items()},
            "dias_restantes": dias_rest,
            "algoritmo": ALGORITHM,
        }
        if mayor_cambio < CAMBIO_MIN * restante:
            decisiones.append(
                Decision(
                    "MANTENER",
                    f"Resultados por sol: {resumen_rps}. La distribución actual ya es casi la "
                    "óptima; no conviene mover presupuesto.",
                    detalle,
                )
            )
        else:
            nuevos = {
                c.tipo_canal: gastado[c.tipo_canal] + nuevo_rest[c.tipo_canal] for c in canales
            }
            sube = nuevo_rest[lider] - actual_rest[lider]
            decisiones.append(
                Decision(
                    "REDISTRIBUIR",
                    f"Resultados por sol: {resumen_rps}. {lider} tiene {pm[lider] * 100:.0f} % de "
                    f"probabilidad de ser el mejor canal, así que recibe {_money(sube, moneda)} "
                    f"más del presupuesto restante ({_money(restante, moneda)}). Cada canal "
                    f"conserva al menos {_money(minimo, moneda)} para seguir aprendiendo.",
                    detalle,
                )
            )

    # 3) Predicción al cierre.
    pred = predecir(rows, restante, rng)
    if pred:
        decisiones.append(
            Decision(
                "PREDICCION",
                f"Con el ritmo de la última semana se esperan unos {pred['resultados_esperados']} "
                f"resultados al cierre (entre {pred['rango'][0]} y {pred['rango'][1]}).",
                pred,
            )
        )
    return CycleResult(decisiones, nuevos, pausar, pred)


def aprendizaje(rows: list[InsightRow], textos: dict[tuple[str, int], str]) -> dict[str, Any]:
    """Resumen de lo que funcionó, para la memoria del negocio y la siguiente propuesta."""
    por_canal: dict[str, _Agg] = defaultdict(_Agg)
    por_var: dict[tuple[str, int], _Agg] = defaultdict(_Agg)
    for r in rows:
        por_canal[r.tipo_canal].add(r)
        por_var[(r.tipo_canal, r.variante)].add(r)
    canales = sorted(por_canal, key=lambda k: por_canal[k].por_sol, reverse=True)
    variantes = sorted(por_var, key=lambda k: por_var[k].por_sol, reverse=True)

    def _var(k: tuple[str, int]) -> dict[str, Any]:
        a = por_var[k]
        return {
            "tipo_canal": k[0],
            "variante": k[1],
            "texto": textos.get(k),
            "resultados_por_sol": round(a.por_sol, 3),
            "ctr": round(a.clics / a.impresiones, 4) if a.impresiones else 0,
        }

    return {
        "mejor_canal": canales[0] if canales else None,
        "canales": {
            k: {
                "resultados_por_sol": round(por_canal[k].por_sol, 3),
                "resultados": por_canal[k].resultados,
            }
            for k in canales
        },
        "mejor_anuncio": _var(variantes[0]) if variantes else None,
        "peor_anuncio": _var(variantes[-1]) if len(variantes) > 1 else None,
    }
