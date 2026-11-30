"""Formato de la propuesta (lo que devuelve el agente) + plantilla de respaldo."""

from decimal import ROUND_DOWN, Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.optimization.engine import DEFAULT_WEIGHTS, OBJECTIVE_AFFINITY
from app.shared.types import CANAL_LEGADO, Objetivo, TipoCanal

CENT = Decimal("0.01")

# Largos de Meta para anuncios de imagen (texto principal: se ven ~125 caracteres antes del
# "Ver más", por eso la primera frase debe funcionar sola).
TEXTO_MIN, TEXTO_MAX = 90, 280
TITULAR_MAX, DESCRIPCION_MAX = 40, 30

# Llamados a la acción de Meta que usamos (subconjunto).
Cta = Literal[
    "LEARN_MORE", "SEND_MESSAGE", "WHATSAPP_MESSAGE", "ORDER_NOW", "CONTACT_US", "SHOP_NOW"
]
CTA_POR_DEFECTO = {
    "FACEBOOK": "LEARN_MORE",
    "INSTAGRAM": "LEARN_MORE",
}


class CanalPropuesto(BaseModel):
    tipo_canal: TipoCanal
    objetivo: Objetivo
    porcentaje: float = Field(ge=1, le=100)
    justificacion: str = Field(max_length=400)
    textos: list[str] = Field(min_length=1, max_length=3)  # texto principal (variantes A/B)
    titular: str = Field(default="", max_length=60)
    descripcion: str = Field(default="", max_length=80)  # bajo el titular (enlace)
    cta: Cta | None = None

    @field_validator("textos")
    @classmethod
    def _recorta(cls, v: list[str]) -> list[str]:
        return [t.strip()[:TEXTO_MAX] for t in v if t.strip()][:3] or ["Conoce nuestra propuesta"]

    @model_validator(mode="after")
    def _cta(self) -> "CanalPropuesto":
        # El botón "Enviar WhatsApp" de Meta exige WhatsApp Business conectado a la página;
        # el destino WhatsApp se resuelve con el enlace wa.me y un botón "Contáctanos".
        if self.cta == "WHATSAPP_MESSAGE":
            self.cta = "CONTACT_US"
        elif self.cta is None:
            self.cta = CTA_POR_DEFECTO[self.tipo_canal]  # type: ignore[assignment]
        self.titular = self.titular.strip()[:TITULAR_MAX]
        self.descripcion = self.descripcion.strip()[:DESCRIPCION_MAX]
        return self


class UbicacionMeta(BaseModel):
    key: str
    name: str
    tipo: str  # city | subcity | neighborhood | region


class InteresMeta(BaseModel):
    id: str
    name: str


class Publico(BaseModel):
    edad_min: int = Field(ge=18, le=65)
    edad_max: int = Field(ge=18, le=65)
    ubicaciones: list[str] = Field(min_length=1, max_length=5)
    intereses: list[str] = Field(default_factory=list, max_length=8)
    # Segmentación real de Meta (solo claves/ids devueltos por las herramientas de búsqueda).
    meta_ubicaciones: list[UbicacionMeta] = Field(default_factory=list, max_length=10)
    meta_intereses: list[InteresMeta] = Field(default_factory=list, max_length=10)
    audiencia_estimada: dict[str, Any] | None = None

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
    calidad: dict[str, Any] | None = None  # resultado de la autocrítica

    @model_validator(mode="before")
    @classmethod
    def _sin_canal_whatsapp(cls, data: Any) -> Any:
        """Propuestas antiguas pueden traer el canal WHATSAPP (ya no existe): se descarta y
        los porcentajes se reparten entre los canales que quedan."""
        if isinstance(data, dict) and isinstance(data.get("canales"), list):
            quedan = [
                c
                for c in data["canales"]
                if not (isinstance(c, dict) and c.get("tipo_canal") == CANAL_LEGADO)
            ]
            data = {**data, "canales": quedan or data["canales"][:0]}
        return data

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
                    "tipo_canal": {"type": "STRING", "enum": ["FACEBOOK", "INSTAGRAM"]},
                    "objetivo": {
                        "type": "STRING",
                        "enum": ["TRAFICO", "LEADS", "CONVERSIONES", "ALCANCE"],
                    },
                    "porcentaje": {"type": "NUMBER"},
                    "justificacion": {"type": "STRING"},
                    "textos": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "titular": {"type": "STRING"},
                    "descripcion": {"type": "STRING"},
                    "cta": {
                        "type": "STRING",
                        "enum": [
                            "LEARN_MORE",
                            "SEND_MESSAGE",
                            "WHATSAPP_MESSAGE",
                            "ORDER_NOW",
                            "CONTACT_US",
                            "SHOP_NOW",
                        ],
                    },
                },
                "required": [
                    "tipo_canal",
                    "objetivo",
                    "porcentaje",
                    "justificacion",
                    "textos",
                    "titular",
                ],
            },
        },
        "publico": {
            "type": "OBJECT",
            "properties": {
                "edad_min": {"type": "INTEGER"},
                "edad_max": {"type": "INTEGER"},
                "ubicaciones": {"type": "ARRAY", "items": {"type": "STRING"}},
                "intereses": {"type": "ARRAY", "items": {"type": "STRING"}},
                "meta_ubicaciones": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "key": {"type": "STRING"},
                            "name": {"type": "STRING"},
                            "tipo": {"type": "STRING"},
                        },
                        "required": ["key", "name", "tipo"],
                    },
                },
                "meta_intereses": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {"id": {"type": "STRING"}, "name": {"type": "STRING"}},
                        "required": ["id", "name"],
                    },
                },
            },
            "required": ["edad_min", "edad_max", "ubicaciones"],
        },
        "recomendaciones": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["resumen", "canales", "publico"],
}

# Respaldo sin IA: gancho + beneficio + diferenciador + llamado a la acción (90–250).
_TEXTOS = {
    "TRAFICO": [
        "¿Buscas algo hecho con cuidado y cerca de ti? En {n} te mostramos todo lo que "
        "preparamos para ti. Entra, mira nuestras opciones y elige la tuya.",
        "Conoce {n} sin moverte de casa: fotos reales, detalles claros y atención cercana. "
        "Descubre lo que tenemos y encuentra lo que necesitas hoy.",
    ],
    "LEADS": [
        "¿Quieres una propuesta a tu medida? En {n} te asesoramos sin compromiso. Déjanos tus "
        "datos y te contactamos hoy mismo con opciones para ti.",
        "Cuéntanos qué necesitas y en {n} te respondemos rápido, con trato directo y opciones "
        "claras. Escríbenos y recibe tu cotización personalizada.",
    ],
    "CONVERSIONES": [
        "Haz tu pedido en {n} en pocos minutos: atención rápida, trato cercano y la calidad que "
        "nuestros clientes recomiendan. Pide hoy y recíbelo sin complicaciones.",
        "¿Antojo o necesidad? En {n} lo resolvemos hoy. Elige lo que quieres, te confirmamos al "
        "instante y lo coordinamos contigo. Haz tu pedido ahora.",
    ],
    "ALCANCE": [
        "Conoce {n}: un negocio del barrio que trabaja con dedicación todos los días. Síguenos y "
        "descubre lo que preparamos para ti y tu familia.",
        "En {n} nos esforzamos por atenderte como mereces. Conócenos, mira lo que hacemos y "
        "cuéntanos qué te gustaría encontrar la próxima vez.",
    ],
}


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
        for k in ("FACEBOOK", "INSTAGRAM")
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
            textos=[t.format(n=negocio) for t in _TEXTOS[objetivo]],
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
