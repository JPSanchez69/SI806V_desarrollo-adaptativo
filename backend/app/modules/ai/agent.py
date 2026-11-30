"""Agente de propuesta de campañas: un solo agente, acotado, con herramientas propias.

1. Fase de herramientas (máx. MAX_TOOL_TURNS): el modelo decide qué consultar (rubro,
   simulación de presupuesto, ubicaciones e intereses reales de Meta, audiencia estimada).
2. Propuesta en JSON con esquema (responseSchema), validada con Pydantic.
3. Autocrítica: reglas duras + crítico LLM con rúbrica; si no aprueba, el agente corrige
   (máx. MAX_ITERACIONES). Solo se aceptan claves de Meta devueltas por las herramientas
   (anti-alucinación).
"""

import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.modules.ai.critic import (
    CRITIC_SCHEMA,
    MAX_ITERACIONES,
    SYSTEM_CRITICO,
    Evaluacion,
    instruccion_correccion,
    reglas,
)
from app.modules.ai.llm import LlmError, LlmPort, LlmResult
from app.modules.ai.proposal import RESPONSE_SCHEMA, Propuesta
from app.modules.meta.graph import MetaApiError, MetaSearchPort
from app.modules.meta.mapping import targeting_meta
from app.modules.optimization.engine import ChannelInput, estimate_reach, optimize_rules_v1
from app.modules.organizations.domain import Industry
from app.modules.plans.domain import Plan

log = logging.getLogger("adaptads.agent")

MAX_TOOL_TURNS = 6

SYSTEM = """Eres el estratega de marketing digital de AdaptAds para negocios de Perú.
Diseñas campañas en Meta para Facebook e Instagram.
Proceso:
1. Consulta perfil_rubro y simula la distribución del presupuesto.
2. Usa buscar_ubicacion_meta con el distrito/ciudad del negocio y buscar_intereses_meta con
   2-3 temas de sus clientes. En el público usa SOLO claves e ids devueltos por esas herramientas.
3. Si puedes, verifica el tamaño del público con estimar_alcance_meta.
Reglas:
- 1 o 2 canales (FACEBOOK, INSTAGRAM) con porcentajes que sumen 100.
- WhatsApp NO es un canal: si el negocio atiende por WhatsApp o el diagnóstico recomienda
  MENSAJES, usa el botón CONTACT_US; el clic lleva al WhatsApp del negocio.
- Por canal, redacta como un copywriter profesional:
  * 2-3 textos principales de 150 a 220 caracteres (nunca menos de 90), cada uno con: gancho
    (pregunta o dato que detenga el scroll) + beneficio concreto + diferenciador REAL del
    negocio (algo del perfil: barrio, años, cómo atiende, qué lo hace especial) + llamado a la
    acción. La primera frase debe funcionar sola (Meta muestra ~125 caracteres antes de
    "Ver más"); el resto amplía con detalles concretos, no repite.
  * Variantes con ÁNGULOS distintos (p. ej. beneficio, cercanía local, ocasión o urgencia
    suave), no la misma frase reescrita.
  * Titular de máx. 40 caracteres, específico (qué ofrece + para quién o dónde).
  * Descripción de máx. 30 caracteres que complemente el titular (p. ej. "Delivery en Los Olivos").
  * Tono profesional y cercano según el rubro; sin emojis en exceso (máx. 1 por texto).
  * Ortografía impecable del español: todas las tildes (único, diseña, escríbenos, aquí) y los
    signos de apertura ¿ ¡. Un texto sin tildes se ve poco profesional y será rechazado.
- Español peruano, claro, sin promesas exageradas ni datos inventados (precios, descuentos o
  direcciones solo si el negocio los dio).
- Sé breve en las justificaciones."""

_CANALES = ["FACEBOOK", "INSTAGRAM"]
_OBJETIVOS = ["TRAFICO", "LEADS", "CONVERSIONES", "ALCANCE"]

TOOLS: list[dict[str, Any]] = [
    {
        "name": "perfil_rubro",
        "description": "Pesos históricos por canal y plantilla del rubro del negocio.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "simular_distribucion",
        "description": "Simula cómo el optimizador de AdaptAds repartiría el presupuesto "
        "entre los canales indicados (respeta mínimos diarios de Meta).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "canales": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "tipo_canal": {"type": "STRING", "enum": _CANALES},
                            "objetivo": {"type": "STRING", "enum": _OBJETIVOS},
                        },
                        "required": ["tipo_canal", "objetivo"],
                    },
                }
            },
            "required": ["canales"],
        },
    },
    {
        "name": "estimar_alcance",
        "description": "Personas alcanzadas aproximadas para un monto en un canal (heurística).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "tipo_canal": {"type": "STRING", "enum": _CANALES},
                "monto": {"type": "NUMBER"},
            },
            "required": ["tipo_canal", "monto"],
        },
    },
    {
        "name": "buscar_ubicacion_meta",
        "description": "Busca en Meta un distrito, ciudad o región de Perú y devuelve sus claves "
        "de segmentación.",
        "parameters": {
            "type": "OBJECT",
            "properties": {"consulta": {"type": "STRING"}},
            "required": ["consulta"],
        },
    },
    {
        "name": "buscar_intereses_meta",
        "description": "Busca intereses de Meta (ej. 'comida rápida', 'fitness') y devuelve ids.",
        "parameters": {
            "type": "OBJECT",
            "properties": {"consulta": {"type": "STRING"}},
            "required": ["consulta"],
        },
    },
    {
        "name": "estimar_alcance_meta",
        "description": "Tamaño real del público en Meta para ubicaciones, edades e intereses.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "claves_ubicacion": {"type": "ARRAY", "items": {"type": "STRING"}},
                "ids_intereses": {"type": "ARRAY", "items": {"type": "STRING"}},
                "edad_min": {"type": "INTEGER"},
                "edad_max": {"type": "INTEGER"},
            },
            "required": ["claves_ubicacion", "edad_min", "edad_max"],
        },
    },
]


@dataclass
class AgentOutcome:
    propuesta: Propuesta
    llm_calls: int
    input_tokens: int
    output_tokens: int
    tools_used: list[str]


@dataclass
class _Vistos:
    """Claves de Meta realmente devueltas por las herramientas (anti-alucinación)."""

    ubicaciones: dict[str, dict[str, Any]] = field(default_factory=dict)
    intereses: dict[str, dict[str, Any]] = field(default_factory=dict)


class ProposalAgent:
    def __init__(
        self,
        llm: LlmPort,
        plan: Plan,
        industry: Industry | None,
        negocio: str,
        contexto: str | None = None,
        meta: MetaSearchPort | None = None,
        ad_account: str = "",
        country: str = "PE",
    ) -> None:
        self._llm = llm
        self._plan = plan
        self._industry = industry
        self._negocio = negocio
        self._contexto = contexto  # perfil del negocio + diagnóstico (memoria del agente)
        self._meta = meta
        self._ad_account = ad_account
        self._country = country
        self._vistos = _Vistos()
        self._calls = self._tin = self._tout = 0

    # ---- herramientas ----

    async def _tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        p = self._plan
        if name == "perfil_rubro":
            ind = self._industry
            return {
                "rubro": ind.code if ind else "generica",
                "nombre": ind.name if ind else "Genérico",
                "pesos_por_canal": ind.default_weights if ind else {},
            }
        if name == "simular_distribucion":
            canales = [
                ChannelInput(c["tipo_canal"], c["objetivo"], Decimal("0"))
                for c in args.get("canales", [])
                if c.get("tipo_canal") in _CANALES
            ]
            res = optimize_rules_v1(
                total=p.presupuesto_total,
                moneda=p.moneda,
                dias=p.dias,
                channels=canales,
                industry_code=self._industry.code if self._industry else None,
                industry_weights=self._industry.default_weights if self._industry else None,
            )
            return {
                "asignaciones": [
                    {
                        "tipo_canal": a.tipo_canal,
                        "monto": float(a.despues),
                        "porcentaje": a.porcentaje,
                        "alcance_estimado": a.alcance_estimado,
                    }
                    for a in res.allocations
                ]
            }
        if name == "estimar_alcance":
            monto = Decimal(str(args.get("monto", 0)))
            return {"alcance": estimate_reach(monto, str(args.get("tipo_canal")), p.moneda)}
        if name in ("buscar_ubicacion_meta", "buscar_intereses_meta", "estimar_alcance_meta"):
            if self._meta is None:
                return {"error": "Meta no disponible; usa ubicaciones e intereses en texto."}
            if name == "buscar_ubicacion_meta":
                res = await self._meta.search_geo(str(args.get("consulta", "")), self._country)
                for u in res:
                    self._vistos.ubicaciones[u["key"]] = u
                return {"resultados": res}
            if name == "buscar_intereses_meta":
                res = await self._meta.search_interests(str(args.get("consulta", "")))
                for i in res:
                    self._vistos.intereses[i["id"]] = i
                return {"resultados": res}
            ubic = [
                self._vistos.ubicaciones[k]
                for k in args.get("claves_ubicacion", [])
                if k in self._vistos.ubicaciones
            ]
            inter = [
                self._vistos.intereses[i]
                for i in args.get("ids_intereses", [])
                if i in self._vistos.intereses
            ]
            if not ubic:
                return {"error": "Primero busca ubicaciones con buscar_ubicacion_meta."}
            spec = targeting_meta(
                ubic, inter, int(args.get("edad_min", 18)), int(args.get("edad_max", 65))
            )
            est = await self._meta.delivery_estimate(self._ad_account, spec, "REACH")
            return est or {"error": "Meta no devolvió estimación."}
        return {"error": f"herramienta desconocida: {name}"}

    def _prompt(self) -> str:
        p = self._plan
        return (
            f"Negocio: {self._negocio}\n"
            f"Descripción: {p.descripcion_negocio or '(sin descripción)'}\n"
            f"Objetivo de la campaña: {p.objetivo}\n"
            f"Presupuesto total: {p.presupuesto_total} {p.moneda} "
            f"del {p.fecha_inicio} al {p.fecha_fin} ({p.dias} días)\n"
            + (f"\n{self._contexto}\n" if self._contexto else "")
            + "Diseña la propuesta de campaña coherente con el perfil y el diagnóstico."
        )

    async def _gen(self, **kwargs: Any) -> LlmResult:
        res = await self._llm.generate(**kwargs)
        self._calls += 1
        self._tin += res.input_tokens
        self._tout += res.output_tokens
        return res

    def _filtrar_meta(self, p: Propuesta) -> None:
        """Descarta claves/ids que el modelo no obtuvo de las herramientas."""
        pub = p.publico
        pub.meta_ubicaciones = [
            u for u in pub.meta_ubicaciones if u.key in self._vistos.ubicaciones
        ]
        pub.meta_intereses = [i for i in pub.meta_intereses if i.id in self._vistos.intereses]

    async def _propuesta_json(self, contents: list[dict[str, Any]], instruccion: str) -> Propuesta:
        contents.append({"role": "user", "parts": [{"text": instruccion}]})
        final = await self._gen(
            system=SYSTEM,
            contents=contents,
            response_schema=RESPONSE_SCHEMA,
            max_output_tokens=1800,
        )
        contents.append({"role": "model", "parts": [{"text": final.text}]})
        try:
            propuesta = Propuesta.model_validate(json.loads(final.text))
        except Exception as exc:
            raise LlmError(f"Respuesta del modelo no válida: {exc}") from exc
        self._filtrar_meta(propuesta)
        return propuesta

    async def _evaluar(self, p: Propuesta) -> Evaluacion:
        graves, leves = reglas(p, self._plan, self._contexto)
        puntaje = 10.0 - 2 * len(graves) - 0.5 * len(leves)
        problemas = list(leves)
        propuesta_json = json.dumps(p.model_dump(exclude={"calidad"}), ensure_ascii=False)
        texto = f"{self._prompt()}\n\nPropuesta:\n{propuesta_json}"
        try:
            res = await self._gen(
                system=SYSTEM_CRITICO,
                contents=[{"role": "user", "parts": [{"text": texto}]}],
                response_schema=CRITIC_SCHEMA,
                max_output_tokens=600,
            )
            data = json.loads(res.text)
            puntaje = min(puntaje, float(data.get("puntaje", puntaje)))
            problemas += [str(x) for x in data.get("problemas", [])][:5]
        except Exception as exc:  # noqa: BLE001 — sin crítico LLM, quedan las reglas
            log.warning("crítico LLM falló: %s", exc)
        return Evaluacion(round(max(0.0, puntaje), 1), problemas, graves)

    async def run(self) -> AgentOutcome:
        contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": self._prompt()}]}]
        used: list[str] = []

        for _ in range(MAX_TOOL_TURNS):
            res = await self._gen(system=SYSTEM, contents=contents, tools=TOOLS)
            fcs = res.function_calls
            if not fcs:
                break
            contents.append({"role": "model", "parts": res.parts})
            responses = []
            for fc in fcs:
                used.append(fc.get("name", "?"))
                try:
                    out = await self._tool(fc.get("name", ""), fc.get("args") or {})
                except MetaApiError as exc:
                    out = {"error": exc.describe()}
                except Exception as exc:  # noqa: BLE001 — se informa al modelo
                    out = {"error": str(exc)}
                responses.append({"functionResponse": {"name": fc.get("name"), "response": out}})
            contents.append({"role": "user", "parts": responses})

        propuesta = await self._propuesta_json(
            contents, "Devuelve ahora la propuesta final en JSON."
        )
        historial: list[dict[str, Any]] = []
        for i in range(MAX_ITERACIONES + 1):
            ev = await self._evaluar(propuesta)
            historial.append({"iteracion": i, "puntaje": ev.puntaje, "graves": len(ev.graves)})
            if ev.aprobada or i == MAX_ITERACIONES:
                break
            propuesta = await self._propuesta_json(contents, instruccion_correccion(ev))

        propuesta.calidad = {
            "puntaje": ev.puntaje,
            "aprobada": ev.aprobada,
            "iteraciones": len(historial) - 1,
            "historial": historial,
            "pendientes": [*ev.graves, *ev.problemas][:6],
        }
        return AgentOutcome(propuesta, self._calls, self._tin, self._tout, used)
