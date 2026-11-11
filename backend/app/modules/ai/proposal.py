"""Formato de la propuesta (lo que devuelve el agente) + plantilla de respaldo."""

from decimal import ROUND_DOWN, Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.optimization.engine import DEFAULT_WEIGHTS, OBJECTIVE_AFFINITY
from app.shared.types import Objetivo, TipoCanal

CENT = Decimal("0.01")


class CanalPropuesto(BaseModel):
    tipo_canal: TipoCanal
    objetivo: Objetivo
    porcentaje: float = Field(ge=1, le=100)
    justificacion: str = Field(max_length=400)
    textos: list[str] = Field(min_length=1, max_length=3)

    @field_validator("textos")
    @classmethod
    def _recorta(cls, v: list[str]) -> list[str]:
        return [t.strip()[:150] for t in v if t.strip()][:3] or ["Conoce nuestra propuesta"]


class Publico(BaseModel):
    edad_min: int = Field(ge=18, le=65)
    edad_max: int = Field(ge=18, le=65)
    ubicaciones: list[str] = Field(min_length=1, max_length=5)
    intereses: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _rango(self) -> "Publico":
        if self.edad_max < self.edad_min:
            self.edad_min, self.edad_max = self.edad_max, self.edad_min
        return self


class Propuesta(BaseModel):
    resumen: str = Field(max_length=600)
    canales: list[CanalPropuesto] = Field(min_length=1, max_length=3)
    publico: Publico
    recomendaciones: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _normaliza(self) -> "Propuesta":
        vistos: dict[str, CanalPropuesto] = {}
        for c in self.canales:  # un canal por tipo (el LLM a veces repite)
            vistos.setdefault(c.tipo_canal, c)
        self.canales = list(vistos.values())
        total = sum(c.porcentaje for c in self.canales)
        for c in self.canales:  # porcentajes que sumen 100
            c.porcentaje = round(c.porcentaje * 100 / total, 1)
        return self

    def montos(self, total: Decimal) -> dict[str, Decimal]:
        """Reparte el total según los porcentajes; Σ == total exacto (centavos)."""
        raw = {c.tipo_canal: total * Decimal(str(c.porcentaje)) / 100 for c in self.canales}
        out = {k: v.quantize(CENT, rounding=ROUND_DOWN) for k, v in raw.items()}
        top = max(self.canales, key=lambda c: c.porcentaje).tipo_canal
        out[top] += total - sum(out.values())
        return out


# Esquema para la salida estructurada de Gemini (subconjunto OpenAPI de Vertex AI).
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "resumen": {"type": "STRING"},
        "canales": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "tipo_canal": {"type": "STRING", "enum": ["FACEBOOK", "INSTAGRAM", "WHATSAPP"]},
                    "objetivo": {
                        "type": "STRING",
                        "enum": ["TRAFICO", "LEADS", "CONVERSIONES", "ALCANCE"],
                    },
                    "porcentaje": {"type": "NUMBER"},
                    "justificacion": {"type": "STRING"},
                    "textos": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": ["tipo_canal", "objetivo", "porcentaje", "justificacion", "textos"],
            },
        },
        "publico": {
            "type": "OBJECT",
            "properties": {
                "edad_min": {"type": "INTEGER"},
                "edad_max": {"type": "INTEGER"},
                "ubicaciones": {"type": "ARRAY", "items": {"type": "STRING"}},
                "intereses": {"type": "ARRAY", "items": {"type": "STRING"}},
            },
            "required": ["edad_min", "edad_max", "ubicaciones"],
        },
        "recomendaciones": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["resumen", "canales", "publico"],
}

_TEXTOS = {
    "TRAFICO": ["Descubre {n}: conoce todo lo que tenemos para ti", "Visítanos hoy y conoce {n}"],
    "LEADS": [
        "¿Te interesa? Déjanos tus datos y te contactamos",
        "Escríbenos y recibe tu cotización",
    ],
    "CONVERSIONES": ["Compra hoy en {n} con atención rápida", "Aprovecha nuestras promociones"],
    "ALCANCE": ["{n}: la opción que estabas buscando", "Conoce {n} y lo que hacemos"],
}
_WA = ["Escríbenos por WhatsApp y te atendemos al instante", "Haz tu pedido por WhatsApp"]


def plantilla(
    *,
    negocio: str,
    objetivo: str,
    industry_code: str | None,
    weights: dict[str, float] | None,
    pais: str = "Perú",
) -> Propuesta:
    """Respaldo determinista (sin LLM): pesos del rubro × afinidad con el objetivo."""
    w = weights or DEFAULT_WEIGHTS
    scores = {
        k: float(w.get(k, 0)) * float(OBJECTIVE_AFFINITY.get(objetivo, {}).get(k, 1))
        for k in ("FACEBOOK", "INSTAGRAM", "WHATSAPP")
    }
    scores = {k: v for k, v in scores.items() if v >= 0.12} or {"FACEBOOK": 1.0}
    total = sum(scores.values())
    canales = [
        CanalPropuesto(
            tipo_canal=k,
            objetivo=objetivo,
            porcentaje=round(v * 100 / total, 1),
            justificacion=f"Peso del canal en el rubro '{industry_code or 'generica'}' "
            f"y afinidad con el objetivo {objetivo}.",
            textos=[t.format(n=negocio) for t in (_WA if k == "WHATSAPP" else _TEXTOS[objetivo])],
        )
        for k, v in sorted(scores.items(), key=lambda kv: -kv[1])
    ]
    return Propuesta(
        resumen=f"Propuesta base para {negocio} generada con reglas del rubro "
        f"(sin IA disponible en este momento).",
        canales=canales,
        publico=Publico(edad_min=18, edad_max=55, ubicaciones=[pais], intereses=[]),
        recomendaciones=["Vuelve a intentar 'Proponer con IA' para textos personalizados."],
    )
