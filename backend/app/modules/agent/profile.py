"""Perfil del negocio (memoria de largo plazo del agente) y banco de preguntas de la entrevista.

Las preguntas son deterministas y priorizadas (slot filling): el agente solo pregunta lo que
falta y lo que cambia la estrategia. El LLM se usa para EXTRAER datos de respuestas libres
(p. ej. "tengo una pollería en Los Olivos hace 2 años, vendo unos 300 pollos al mes") y así
saltar preguntas ya respondidas, y para el DIAGNÓSTICO final.
"""

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

Etapa = Literal["NUEVO", "CRECIMIENTO", "CONSOLIDADO"]
ObjetivoMarketing = Literal["RECONOCIMIENTO", "TRAFICO", "MENSAJES", "LEADS", "VENTAS"]

RANGOS_CLIENTES = ["0", "1-50", "51-200", "201-1000", "1000+"]
RANGOS_VENTAS = ["< S/ 5k", "S/ 5k-20k", "S/ 20k-100k", "> S/ 100k"]
RANGOS_SEGUIDORES = ["0", "< 500", "500-5k", "> 5k"]


class Ubicacion(BaseModel):
    distrito: str | None = None
    ciudad: str | None = None
    direccion: str | None = None
    atiende: Literal["LOCAL", "DELIVERY", "AMBOS", "ONLINE"] | None = None
    radio_km: float | None = Field(default=None, ge=0, le=500)


class Clientes(BaseModel):
    clientes_mes: str | None = None  # uno de RANGOS_CLIENTES
    edad_min: int | None = Field(default=None, ge=13, le=80)
    edad_max: int | None = Field(default=None, ge=13, le=80)
    perfil: str | None = None  # quiénes son y cómo llegan hoy
    ticket_promedio: float | None = Field(default=None, ge=0)


class Presencia(BaseModel):
    facebook: bool | None = None
    instagram: bool | None = None
    seguidores: str | None = None  # uno de RANGOS_SEGUIDORES
    whatsapp_business: bool | None = None
    web: str | None = None


class BusinessProfile(BaseModel):
    descripcion: str | None = None
    antiguedad_meses: int | None = Field(default=None, ge=0, le=1200)
    ventas_mes: str | None = None  # uno de RANGOS_VENTAS
    diferenciadores: str | None = None
    objetivo_texto: str | None = None  # lo que pidió el usuario, tal cual
    ubicacion: Ubicacion = Field(default_factory=Ubicacion)
    clientes: Clientes = Field(default_factory=Clientes)
    presencia: Presencia = Field(default_factory=Presencia)
    # Memoria de resultados: lo aprendido al cerrar cada campaña real (lo escribe el sistema).
    historial_resultados: list[dict[str, Any]] = Field(default_factory=list)

    def get(self, path: str) -> Any:
        obj: Any = self
        for part in path.split("."):
            obj = getattr(obj, part, None)
            if obj is None:
                return None
        return obj

    def set(self, path: str, value: Any) -> None:
        *parents, last = path.split(".")
        obj: Any = self
        for part in parents:
            obj = getattr(obj, part)
        setattr(obj, last, value)

    def merge(self, other: dict[str, Any]) -> list[str]:
        """Aplica datos (p. ej. extraídos por el LLM) sin pisar con vacíos. Devuelve rutas."""
        changed: list[str] = []
        for key, value in other.items():
            if isinstance(value, dict) and key in ("ubicacion", "clientes", "presencia"):
                for sub, v in value.items():
                    if v not in (None, "", []) and hasattr(getattr(self, key), sub):
                        self.set(f"{key}.{sub}", v)
                        changed.append(f"{key}.{sub}")
            elif key == "historial_resultados":
                continue  # solo lo escribe el ciclo adaptativo, nunca la extracción del LLM
            elif value not in (None, "", []) and key in type(self).model_fields:
                setattr(self, key, value)
                changed.append(key)
        # Revalidar tipos y rangos de lo que llegó del LLM.
        validated = BusinessProfile.model_validate(self.model_dump())
        self.__dict__.update(validated.__dict__)
        return changed

    def resumen(self) -> str:
        u, c, p = self.ubicacion, self.clientes, self.presencia
        partes = [
            f"Negocio: {self.descripcion}" if self.descripcion else None,
            f"Ubicación: {', '.join(x for x in (u.distrito, u.ciudad) if x)}"
            if (u.distrito or u.ciudad)
            else None,
            f"Atiende: {u.atiende}" + (f" (radio {u.radio_km:g} km)" if u.radio_km else "")
            if u.atiende
            else None,
            f"Antigüedad: {self.antiguedad_meses} meses"
            if self.antiguedad_meses is not None
            else None,
            f"Clientes/mes: {c.clientes_mes}" if c.clientes_mes else None,
            f"Clientes actuales: {c.perfil}" if c.perfil else None,
            f"Edad clientes: {c.edad_min}-{c.edad_max}" if c.edad_min and c.edad_max else None,
            f"Ticket promedio: S/ {c.ticket_promedio:g}" if c.ticket_promedio else None,
            f"Ventas/mes: {self.ventas_mes}" if self.ventas_mes else None,
            "Redes: "
            + ", ".join(n for n, v in (("Facebook", p.facebook), ("Instagram", p.instagram)) if v)
            + (f" ({p.seguidores} seguidores)" if p.seguidores else "")
            if (p.facebook or p.instagram)
            else ("Sin redes sociales" if p.facebook is False and p.instagram is False else None),
            f"WhatsApp Business: {'sí' if p.whatsapp_business else 'no'}"
            if p.whatsapp_business is not None
            else None,
            f"Diferenciadores: {self.diferenciadores}" if self.diferenciadores else None,
            f"Objetivo declarado: {self.objetivo_texto}" if self.objetivo_texto else None,
            *(
                f"Resultado de la campaña «{h.get('plan')}»: mejor canal {h.get('mejor_canal')}"
                + (
                    f"; mejor anuncio {h['mejor_anuncio']['tipo_canal']} "
                    f"({h['mejor_anuncio']['resultados_por_sol']} resultados por sol)"
                    + (
                        f": «{h['mejor_anuncio']['texto']}»"
                        if h["mejor_anuncio"].get("texto")
                        else ""
                    )
                    if h.get("mejor_anuncio")
                    else ""
                )
                for h in self.historial_resultados[:3]
            ),
        ]
        return "\n".join(x for x in partes if x)


@dataclass(frozen=True)
class Pregunta:
    id: str
    campo: str  # ruta en BusinessProfile
    texto: str
    tipo: Literal["opcion", "texto", "numero", "si_no"]
    peso: float  # importancia para la estrategia (suma ≈ 1)
    opciones: tuple[str, ...] = ()
    condicion: str | None = None  # id de regla que decide si aplica

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "texto": self.texto,
            "tipo": self.tipo,
            "opciones": list(self.opciones),
        }


# Orden = prioridad. Pesos: cuánto aporta cada dato a una buena estrategia.
PREGUNTAS: tuple[Pregunta, ...] = (
    Pregunta(
        "descripcion",
        "descripcion",
        "Cuéntame brevemente qué vende tu negocio y qué lo hace especial.",
        "texto",
        0.14,
    ),
    Pregunta(
        "ubicacion",
        "ubicacion.distrito",
        "¿En qué distrito y ciudad está tu negocio?",
        "texto",
        0.14,
    ),
    Pregunta(
        "atiende",
        "ubicacion.atiende",
        "¿Cómo atiendes a tus clientes?",
        "opcion",
        0.08,
        ("LOCAL", "DELIVERY", "AMBOS", "ONLINE"),
    ),
    Pregunta(
        "radio",
        "ubicacion.radio_km",
        "¿Hasta cuántos km de distancia llegas con delivery?",
        "numero",
        0.04,
        condicion="hace_delivery",
    ),
    Pregunta(
        "antiguedad", "antiguedad_meses", "¿Hace cuántos meses funciona tu negocio?", "numero", 0.08
    ),
    Pregunta(
        "clientes_mes",
        "clientes.clientes_mes",
        "Aproximadamente, ¿cuántos clientes atiendes al mes?",
        "opcion",
        0.12,
        RANGOS_CLIENTES,
    ),
    Pregunta(
        "perfil_clientes",
        "clientes.perfil",
        "¿Quiénes son tus clientes hoy y cómo te encuentran? "
        "(edad, tipo de persona, recomendación, redes…)",
        "texto",
        0.12,
    ),
    Pregunta(
        "redes",
        "presencia.instagram",
        "¿Tu negocio ya tiene Instagram o Facebook activos?",
        "si_no",
        0.08,
    ),
    Pregunta(
        "seguidores",
        "presencia.seguidores",
        "¿Cuántos seguidores tienes en total?",
        "opcion",
        0.06,
        RANGOS_SEGUIDORES,
        condicion="tiene_redes",
    ),
    Pregunta(
        "whatsapp",
        "presencia.whatsapp_business",
        "¿Recibes pedidos o consultas por WhatsApp?",
        "si_no",
        0.08,
    ),
    Pregunta(
        "ventas_mes",
        "ventas_mes",
        "¿En qué rango están tus ventas mensuales? (es opcional, nos ayuda a dimensionar)",
        "opcion",
        0.06,
        RANGOS_VENTAS,
    ),
)

MAX_PREGUNTAS = 6
UMBRAL_COMPLETITUD = 0.75


def aplica(p: Pregunta, perfil: BusinessProfile) -> bool:
    if p.condicion == "hace_delivery":
        return perfil.ubicacion.atiende in ("DELIVERY", "AMBOS")
    if p.condicion == "tiene_redes":
        return bool(perfil.presencia.instagram or perfil.presencia.facebook)
    return True


def completitud(perfil: BusinessProfile) -> float:
    """Proporción (ponderada) de datos clave conocidos, solo sobre preguntas que aplican."""
    total = sum(p.peso for p in PREGUNTAS if aplica(p, perfil))
    conocido = sum(
        p.peso for p in PREGUNTAS if aplica(p, perfil) and perfil.get(p.campo) is not None
    )
    return round(conocido / total, 3) if total else 1.0


def siguiente_pregunta(perfil: BusinessProfile, ya_preguntadas: list[str]) -> Pregunta | None:
    for p in PREGUNTAS:
        if p.id in ya_preguntadas or not aplica(p, perfil):
            continue
        if perfil.get(p.campo) is None:
            return p
    return None


def pregunta_por_id(pid: str) -> Pregunta | None:
    return next((p for p in PREGUNTAS if p.id == pid), None)


def aplicar_respuesta(perfil: BusinessProfile, p: Pregunta, valor: Any) -> None:
    """Respuesta estructurada (botón/número) → perfil. El texto libre lo interpreta el LLM."""
    if valor is None or valor == "":
        return
    if p.tipo == "numero":
        valor = float(str(valor).replace(",", "."))
        if p.campo == "antiguedad_meses":
            valor = int(valor)
    if p.tipo == "si_no":
        valor = str(valor).lower() in ("si", "sí", "true", "1", "yes")
        if p.id == "redes":  # la misma respuesta cubre ambas redes
            perfil.presencia.facebook = (
                valor if perfil.presencia.facebook is None else perfil.presencia.facebook
            )
    if p.tipo == "opcion" and p.opciones and valor not in p.opciones:
        raise ValueError(f"Opción inválida para {p.id}")
    perfil.set(p.campo, valor)
    BusinessProfile.model_validate(perfil.model_dump())


@dataclass
class EstadoEntrevista:
    """Resultado de un paso de la entrevista (lo que la app muestra)."""

    mensajes: list[dict[str, Any]] = field(default_factory=list)
    pregunta: Pregunta | None = None
    terminado: bool = False
