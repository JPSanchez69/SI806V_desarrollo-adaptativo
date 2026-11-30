"""Datos de la CAMPAÑA que pide el asistente (no del negocio): presupuesto y duración.

Se preguntan solo al crear un plan nuevo con el asistente, después de conocer el negocio.
Si el usuario no los da, el agente propone valores razonables y explica por qué.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.modules.agent.profile import Pregunta

DIAS_POR_DEFECTO = 14
CANALES_POR_DEFECTO = 2  # Facebook + Instagram
MIN_DIARIO_PEN = Decimal("5")  # mínimo diario de Meta por canal (referencial)

PREGUNTAS_CAMPANA: tuple[Pregunta, ...] = (
    Pregunta(
        "presupuesto",
        "campana.presupuesto",
        "¿Cuánto quieres invertir en total en esta campaña? (en soles; si no sabes, "
        "responde 0 y te recomiendo un monto)",
        "numero",
        0.0,
    ),
    Pregunta(
        "duracion",
        "campana.dias",
        "¿Cuántos días quieres que dure la campaña?",
        "opcion",
        0.0,
        ("7", "14", "30"),
    ),
)


def pregunta_campana(pid: str | None) -> Pregunta | None:
    return next((p for p in PREGUNTAS_CAMPANA if p.id == pid), None)


def siguiente_pregunta_campana(campana: dict[str, Any], ya: list[str]) -> Pregunta | None:
    for p in PREGUNTAS_CAMPANA:
        clave = p.campo.split(".")[1]
        if p.id not in ya and campana.get(clave) is None:
            return p
    return None


def _numero(valor: Any) -> float | None:
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    m = re.search(r"\d+(?:[.,]\d+)?", str(valor).replace(" ", ""))
    return float(m.group(0).replace(",", ".")) if m else None


def aplicar_respuesta_campana(campana: dict[str, Any], p: Pregunta, valor: Any) -> None:
    n = _numero(valor)
    if p.id == "presupuesto":
        campana["presupuesto"] = round(n, 2) if n and n > 0 else 0.0  # 0 = "recomiéndame"
    elif p.id == "duracion" and n:
        campana["dias"] = int(min(max(n, 3), 90))


@dataclass(frozen=True)
class CampanaResuelta:
    presupuesto: Decimal
    fecha_inicio: date
    fecha_fin: date
    supuestos: list[str]


def resolver_campana(
    campana: dict[str, Any], minimo_diario_diag: float | None, hoy: date | None = None
) -> CampanaResuelta:
    """Completa lo que falte con valores razonables y explica cada supuesto."""
    supuestos: list[str] = []
    hoy = hoy or date.today()
    dias = int(campana.get("dias") or 0)
    if dias <= 0:
        dias = DIAS_POR_DEFECTO
        supuestos.append(
            f"Duración: {dias} días (suficiente para que el agente aprenda qué anuncio funciona)."
        )
    diario_canal = max(Decimal(str(minimo_diario_diag or 0)) / CANALES_POR_DEFECTO, MIN_DIARIO_PEN)
    minimo = (diario_canal * CANALES_POR_DEFECTO * dias).quantize(Decimal("1"))
    pedido = Decimal(str(campana.get("presupuesto") or 0))
    if pedido <= 0:
        presupuesto = minimo
        supuestos.append(
            f"Presupuesto: S/ {presupuesto} (mínimo recomendado: S/ {diario_canal:.0f} por día en "
            f"Facebook y en Instagram durante {dias} días)."
        )
    elif pedido < minimo:
        presupuesto = minimo
        supuestos.append(
            f"Presupuesto: subí de S/ {pedido:.0f} a S/ {minimo} porque Meta necesita al menos "
            f"S/ {diario_canal:.0f} diarios por canal para entregar los anuncios."
        )
    else:
        presupuesto = pedido.quantize(Decimal("0.01"))
    inicio = hoy + timedelta(days=1)
    if not campana.get("inicio"):
        supuestos.append("Inicio: mañana (puedes cambiar las fechas antes de lanzar).")
    return CampanaResuelta(presupuesto, inicio, inicio + timedelta(days=dias - 1), supuestos)
