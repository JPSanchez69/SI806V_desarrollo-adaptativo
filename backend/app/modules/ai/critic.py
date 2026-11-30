"""Autocrítica de la propuesta: reglas duras (deterministas) + crítico LLM con rúbrica.

El agente genera → el crítico evalúa → si no alcanza el umbral, el agente corrige con la
lista de problemas (máximo MAX_ITERACIONES). Así "mejora en bucle" de forma acotada.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.modules.ai.proposal import TEXTO_MIN, Propuesta
from app.modules.optimization.engine import MIN_DAILY
from app.modules.plans.domain import Plan

UMBRAL = 7.0
MAX_ITERACIONES = 2

# Palabras frecuentes en anuncios que casi siempre llevan tilde (detecta textos sin tildes).
_SIN_TILDE = re.compile(
    r"\b(?:unico|unica|aqui|tambien|ademas|rapido|rapida|disena|escribenos|pidelo|llevate|"
    r"conocenos|visitanos|facil|dias|telefono|atencion|informacion|envio|cotizacion|pagina)\b",
    re.IGNORECASE,
)

# Promesas que Meta rechaza o que engañan al cliente.
_PROMESAS = re.compile(
    r"garantiza|100\s*%|el mejor del per[uú]|n[uú]mero 1|cura|sin riesgo|gratis para siempre",
    re.IGNORECASE,
)
# Superlativos no verificables: no se rechazan, pero restan puntaje y se piden corregir.
_SUPERLATIVOS = re.compile(r"\b(el|la|los|las) mejor(es)?\b", re.IGNORECASE)
_PRECIO = re.compile(r"(s/\s*\d|\d+\s*%\s*(de\s*)?(dscto|descuento|off))", re.IGNORECASE)


@dataclass
class Evaluacion:
    puntaje: float
    problemas: list[str] = field(default_factory=list)
    graves: list[str] = field(default_factory=list)

    @property
    def aprobada(self) -> bool:
        return not self.graves and self.puntaje >= UMBRAL


def reglas(p: Propuesta, plan: Plan, contexto: str | None) -> tuple[list[str], list[str]]:
    """Devuelve (graves, leves). Graves = obligan a corregir."""
    graves: list[str] = []
    leves: list[str] = []
    minimo = MIN_DAILY.get(plan.moneda, Decimal("0"))
    for c in p.canales:
        diario = plan.presupuesto_total * Decimal(str(c.porcentaje)) / 100 / plan.dias
        if minimo and diario < minimo:
            graves.append(
                f"{c.tipo_canal}: {diario:.2f} {plan.moneda}/día es menos que el mínimo de "
                f"{minimo} {plan.moneda}/día; quita canales o sube su porcentaje."
            )
        if not c.titular:
            leves.append(f"{c.tipo_canal}: falta el titular del anuncio.")
        if not c.descripcion:
            leves.append(f"{c.tipo_canal}: falta la descripción (máx. 30 caracteres).")
        inicios = [t[:30].lower() for t in c.textos]
        if len(set(inicios)) < len(inicios):
            leves.append(f"{c.tipo_canal}: las variantes empiezan igual; usa ángulos distintos.")
        for t in c.textos:
            if len(t) < TEXTO_MIN:
                graves.append(
                    f"{c.tipo_canal}: texto muy corto ({len(t)} caracteres) «{t[:60]}»: escribe "
                    f"{TEXTO_MIN}–250 con gancho, beneficio concreto, diferenciador y llamado a "
                    "la acción."
                )
            elif len(t) > 250:
                leves.append(f"{c.tipo_canal}: un texto supera 250 caracteres.")
            sin_tilde = _SIN_TILDE.findall(t)
            if sin_tilde:
                graves.append(
                    f"{c.tipo_canal}: faltan tildes en «{', '.join(sorted(set(sin_tilde))[:4])}»: "
                    "corrige la ortografía."
                )
            if _PROMESAS.search(t):
                graves.append(f"{c.tipo_canal}: promesa no verificable en «{t[:60]}».")
            if _SUPERLATIVOS.search(t) and not _PROMESAS.search(t):
                leves.append(f"{c.tipo_canal}: superlativo no verificable en «{t[:60]}».")
            if _PRECIO.search(t) and not (contexto and _PRECIO.search(contexto)):
                graves.append(
                    f"{c.tipo_canal}: menciona precio/descuento que el negocio no indicó: "
                    f"«{t[:60]}»."
                )
    if (
        contexto
        and "objetivo de marketing MENSAJES" in contexto
        and not any(c.cta in ("CONTACT_US", "SEND_MESSAGE") for c in p.canales)
    ):
        leves.append(
            "El diagnóstico recomienda MENSAJES: usa el botón CONTACT_US para que el clic "
            "lleve al WhatsApp del negocio."
        )
    pub = p.publico
    if not pub.meta_ubicaciones:
        leves.append("El público no tiene ubicaciones de Meta: usa buscar_ubicacion_meta.")
    rango = pub.edad_max - pub.edad_min
    if rango > 40 and plan.presupuesto_total / plan.dias < 30:
        leves.append(
            f"Rango de edad muy amplio ({pub.edad_min}-{pub.edad_max}) para el presupuesto."
        )
    return graves, leves


SYSTEM_CRITICO = """Eres un auditor exigente de campañas de Meta para pymes de Perú.
Evalúa la propuesta con esta rúbrica (0-10): coherencia con el perfil y el diagnóstico (2),
público concreto y realista para el presupuesto (2), calidad PROFESIONAL de los textos: gancho,
beneficio concreto, diferenciador real del negocio, llamado a la acción, variantes con ángulos
distintos, titular específico y sin promesas inventadas (4), distribución de presupuesto sensata
(2). Un texto genérico que serviría para cualquier negocio no pasa de 5 en ese criterio, y
las faltas de ortografía (tildes ausentes, sin ¿ ¡ de apertura) se señalan como problema.
Sé breve y concreto en los problemas."""

CRITIC_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "puntaje": {"type": "NUMBER"},
        "problemas": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["puntaje", "problemas"],
}


def instruccion_correccion(ev: Evaluacion) -> str:
    items = "\n".join(f"- {x}" for x in [*ev.graves, *ev.problemas][:8])
    return (
        f"Un auditor revisó tu propuesta (puntaje {ev.puntaje:.1f}/10). Corrige estos problemas "
        f"y devuelve la propuesta completa en JSON:\n{items}"
    )
