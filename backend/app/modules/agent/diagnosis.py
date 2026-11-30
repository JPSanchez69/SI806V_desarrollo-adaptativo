"""Diagnóstico experto: etapa del negocio, objetivo real de marketing y embudo recomendado.

Dos caminos con la misma salida validada (`Diagnostico`):
- LLM con conocimiento experto (playbook) → personalizado.
- Reglas (respaldo) → determinista; funciona sin IA.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.agent.profile import BusinessProfile, Etapa, ObjetivoMarketing
from app.shared.types import CANAL_LEGADO, Objetivo, TipoCanal

# Objetivo de marketing → objetivo del plan (los objetivos que entiende el optimizador/Meta).
A_OBJETIVO_PLAN: dict[str, str] = {
    "RECONOCIMIENTO": "ALCANCE",
    "TRAFICO": "TRAFICO",
    "MENSAJES": "LEADS",
    "LEADS": "LEADS",
    "VENTAS": "CONVERSIONES",
}

# Conocimiento experto curado (resumen que recibe el modelo y que usan las reglas).
PLAYBOOK = """Playbook AdaptAds (marketing digital para pymes en Perú):
- Etapa NUEVO (poca antigüedad, pocos clientes o sin redes): primero RECONOCIMIENTO local
  (alcance en radio corto, frecuencia 2-3), luego MENSAJES por WhatsApp. No optimizar a ventas
  sin historial: el algoritmo de Meta no tiene datos para aprender.
- Etapa CRECIMIENTO (clientes recurrentes, algo de redes): embudo 30/70 entre descubrimiento
  y conversación/leads; retargeting a quienes interactuaron; probar 2-3 ángulos creativos.
- Etapa CONSOLIDADO (alto volumen o ventas): mayor peso a conversión (VENTAS) con
  remarketing; reconocimiento solo para lanzamientos o nuevas zonas.
- Negocios locales con delivery: segmentar por radio real de entrega; horarios de mayor
  demanda. Servicios profesionales: LEADS con formulario o WhatsApp.
- Presupuestos pequeños (< S/ 30 al día): concentrar en 1-2 canales; mínimo ~S/ 5 al día
  por conjunto de anuncios.
- "Quiero hacerme conocido" ≈ RECONOCIMIENTO, pero si ya tiene clientes y quiere vender,
  conviene MENSAJES/LEADS. Pregunta qué significa "éxito" para el negocio."""

Fase = Literal["DESCUBRIMIENTO", "CONSIDERACION", "CONVERSION"]


class FaseEmbudo(BaseModel):
    fase: Fase
    objetivo: ObjetivoMarketing
    porcentaje: float = Field(ge=0, le=100)
    por_que: str = Field(max_length=300)


class Diagnostico(BaseModel):
    etapa: Etapa
    objetivo_marketing: ObjetivoMarketing
    objetivo_plan: Objetivo
    resumen: str = Field(max_length=700)
    embudo: list[FaseEmbudo] = Field(min_length=1, max_length=3)
    canales_sugeridos: list[TipoCanal] = Field(min_length=1, max_length=3)
    presupuesto_minimo_diario_pen: float = Field(ge=0)
    riesgos: list[str] = Field(default_factory=list, max_length=4)
    siguientes_pasos: list[str] = Field(default_factory=list, max_length=4)
    origen: Literal["IA", "REGLAS"] = "REGLAS"

    @field_validator("canales_sugeridos", mode="before")
    @classmethod
    def _sin_whatsapp(cls, v: Any) -> Any:
        # Diagnósticos antiguos podían sugerir WHATSAPP, que ya no es canal.
        if isinstance(v, list):
            v = [c for c in v if c != CANAL_LEGADO] or ["FACEBOOK", "INSTAGRAM"]
        return v

    @model_validator(mode="after")
    def _coherencia(self) -> "Diagnostico":
        # El objetivo del plan siempre deriva del objetivo de marketing (no del LLM).
        self.objetivo_plan = A_OBJETIVO_PLAN[self.objetivo_marketing]  # type: ignore[assignment]
        total = sum(f.porcentaje for f in self.embudo) or 1
        for f in self.embudo:
            f.porcentaje = round(f.porcentaje * 100 / total, 1)
        self.canales_sugeridos = list(dict.fromkeys(self.canales_sugeridos))
        return self


DIAGNOSIS_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "etapa": {"type": "STRING", "enum": ["NUEVO", "CRECIMIENTO", "CONSOLIDADO"]},
        "objetivo_marketing": {
            "type": "STRING",
            "enum": ["RECONOCIMIENTO", "TRAFICO", "MENSAJES", "LEADS", "VENTAS"],
        },
        "objetivo_plan": {
            "type": "STRING",
            "enum": ["TRAFICO", "LEADS", "CONVERSIONES", "ALCANCE"],
        },
        "resumen": {"type": "STRING"},
        "embudo": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "fase": {
                        "type": "STRING",
                        "enum": ["DESCUBRIMIENTO", "CONSIDERACION", "CONVERSION"],
                    },
                    "objetivo": {
                        "type": "STRING",
                        "enum": ["RECONOCIMIENTO", "TRAFICO", "MENSAJES", "LEADS", "VENTAS"],
                    },
                    "porcentaje": {"type": "NUMBER"},
                    "por_que": {"type": "STRING"},
                },
                "required": ["fase", "objetivo", "porcentaje", "por_que"],
            },
        },
        "canales_sugeridos": {
            "type": "ARRAY",
            "items": {"type": "STRING", "enum": ["FACEBOOK", "INSTAGRAM"]},
        },
        "presupuesto_minimo_diario_pen": {"type": "NUMBER"},
        "riesgos": {"type": "ARRAY", "items": {"type": "STRING"}},
        "siguientes_pasos": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": [
        "etapa",
        "objetivo_marketing",
        "objetivo_plan",
        "resumen",
        "embudo",
        "canales_sugeridos",
        "presupuesto_minimo_diario_pen",
    ],
}


# ---------------- Respaldo por reglas ----------------

_NUEVO = {"0", "1-50"}
_POCOS_SEGUIDORES = {"0", "< 500"}


def etapa_por_reglas(p: BusinessProfile) -> str:
    if p.clientes.clientes_mes == "1000+" or p.ventas_mes == "> S/ 100k":
        return "CONSOLIDADO"
    nuevo = (
        (p.antiguedad_meses is not None and p.antiguedad_meses < 6)
        or p.clientes.clientes_mes in _NUEVO
        or (p.presencia.seguidores in _POCOS_SEGUIDORES and p.clientes.clientes_mes is None)
    )
    return "NUEVO" if nuevo else "CRECIMIENTO"


_PALABRAS = (
    ("RECONOCIMIENTO", ("conocid", "visib", "marca", "reconoc", "alcance", "que me vean")),
    ("MENSAJES", ("whatsapp", "mensaj", "pedido", "consulta")),
    ("VENTAS", ("vender", "venta", "compr")),
    ("LEADS", ("cliente", "contacto", "cotiza", "registro", "prospect")),
    ("TRAFICO", ("visita", "web", "tienda online", "página")),
)


def objetivo_por_reglas(p: BusinessProfile, etapa: str) -> str:
    texto = (p.objetivo_texto or "").lower()
    for objetivo, claves in _PALABRAS:
        if any(c in texto for c in claves):
            if objetivo == "RECONOCIMIENTO" and etapa == "CONSOLIDADO":
                return "VENTAS"  # ya es conocido: "hacerse conocido" suele ser vender más
            return objetivo
    return {"NUEVO": "RECONOCIMIENTO", "CRECIMIENTO": "MENSAJES", "CONSOLIDADO": "VENTAS"}[etapa]


def diagnostico_por_reglas(p: BusinessProfile) -> Diagnostico:
    etapa = etapa_por_reglas(p)
    objetivo = objetivo_por_reglas(p, etapa)
    whatsapp = p.presencia.whatsapp_business or p.ubicacion.atiende in ("DELIVERY", "AMBOS")
    if etapa == "NUEVO":
        embudo = [
            FaseEmbudo(
                fase="DESCUBRIMIENTO",
                objetivo="RECONOCIMIENTO",
                porcentaje=60,
                por_que="Negocio poco conocido: primero que la zona lo vea.",
            ),
            FaseEmbudo(
                fase="CONVERSION",
                objetivo="MENSAJES" if whatsapp else "LEADS",
                porcentaje=40,
                por_que="Convertir el interés en conversaciones o contactos.",
            ),
        ]
    elif etapa == "CRECIMIENTO":
        embudo = [
            FaseEmbudo(
                fase="DESCUBRIMIENTO",
                objetivo="RECONOCIMIENTO",
                porcentaje=30,
                por_que="Sumar nuevas personas de la zona.",
            ),
            FaseEmbudo(
                fase="CONVERSION",
                objetivo=objetivo if objetivo != "RECONOCIMIENTO" else "MENSAJES",
                porcentaje=70,
                por_que="Ya hay demanda: priorizar pedidos y contactos.",
            ),
        ]
    else:
        embudo = [
            FaseEmbudo(
                fase="CONSIDERACION",
                objetivo="TRAFICO",
                porcentaje=30,
                por_que="Remarketing a quienes ya conocen la marca.",
            ),
            FaseEmbudo(
                fase="CONVERSION",
                objetivo="VENTAS",
                porcentaje=70,
                por_que="Volumen suficiente para optimizar a ventas.",
            ),
        ]
    # WhatsApp ya no es canal: si el negocio atiende por WhatsApp, los anuncios de
    # Facebook/Instagram llevan el botón "Contáctanos" hacia su WhatsApp.
    canales: list[str] = ["INSTAGRAM", "FACEBOOK"]
    return Diagnostico(
        etapa=etapa,  # type: ignore[arg-type]
        objetivo_marketing=objetivo,  # type: ignore[arg-type]
        objetivo_plan="ALCANCE",  # se recalcula en el validador
        resumen=f"Negocio en etapa {etapa.lower()}; objetivo recomendado: {objetivo.lower()}.",
        embudo=embudo,
        canales_sugeridos=canales,  # type: ignore[arg-type]
        presupuesto_minimo_diario_pen=5.0 * len(canales),
        riesgos=["Diagnóstico por reglas: completa tu perfil para una estrategia más precisa."],
        siguientes_pasos=["Crear el plan con este objetivo", "Proponer la campaña con IA"],
        origen="REGLAS",
    )


# ---------------- Prompts del LLM ----------------

SYSTEM_DIAGNOSTICO = (
    "Eres un consultor senior de marketing digital para pymes de Perú. Con el perfil del "
    "negocio, diagnostica su etapa, el objetivo de marketing que realmente le conviene (aunque "
    "el empresario lo haya dicho de forma vaga) y el embudo recomendado. Sé concreto, honesto "
    "con los riesgos y escribe para alguien que recién empieza en marketing digital.\n\n" + PLAYBOOK
)

SYSTEM_EXTRACCION = (
    "Extraes datos de un negocio a partir de lo que escribe su dueño. Devuelve SOLO los campos "
    "que el texto menciona explícitamente o que son inequívocos; deja fuera lo demás. "
    "Rangos permitidos: clientes_mes en ['0','1-50','51-200','201-1000','1000+']; "
    "ventas_mes en ['< S/ 5k','S/ 5k-20k','S/ 20k-100k','> S/ 100k']; "
    "seguidores en ['0','< 500','500-5k','> 5k']; "
    "atiende en ['LOCAL','DELIVERY','AMBOS','ONLINE']. "
    "antiguedad_meses en meses (2 años = 24)."
)

EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "descripcion": {"type": "STRING"},
        "antiguedad_meses": {"type": "INTEGER"},
        "ventas_mes": {
            "type": "STRING",
            "enum": ["< S/ 5k", "S/ 5k-20k", "S/ 20k-100k", "> S/ 100k"],
        },
        "diferenciadores": {"type": "STRING"},
        "ubicacion": {
            "type": "OBJECT",
            "properties": {
                "distrito": {"type": "STRING"},
                "ciudad": {"type": "STRING"},
                "atiende": {"type": "STRING", "enum": ["LOCAL", "DELIVERY", "AMBOS", "ONLINE"]},
                "radio_km": {"type": "NUMBER"},
            },
        },
        "clientes": {
            "type": "OBJECT",
            "properties": {
                "clientes_mes": {
                    "type": "STRING",
                    "enum": ["0", "1-50", "51-200", "201-1000", "1000+"],
                },
                "edad_min": {"type": "INTEGER"},
                "edad_max": {"type": "INTEGER"},
                "perfil": {"type": "STRING"},
                "ticket_promedio": {"type": "NUMBER"},
            },
        },
        "presencia": {
            "type": "OBJECT",
            "properties": {
                "facebook": {"type": "BOOLEAN"},
                "instagram": {"type": "BOOLEAN"},
                "seguidores": {"type": "STRING", "enum": ["0", "< 500", "500-5k", "> 5k"]},
                "whatsapp_business": {"type": "BOOLEAN"},
                "web": {"type": "STRING"},
            },
        },
    },
}
