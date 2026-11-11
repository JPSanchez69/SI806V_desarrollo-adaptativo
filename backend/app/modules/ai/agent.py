"""Agente de propuesta de campañas: un solo agente, acotado, con herramientas propias.

1. Fase de herramientas (máx. MAX_TOOL_TURNS): el modelo decide qué consultar
   (perfil del rubro, simulación de distribución, alcance estimado) vía function calling.
2. Fase final: el modelo devuelve la propuesta como JSON con esquema (responseSchema),
   que se valida con Pydantic. Si no es válida, el servicio cae a la plantilla.
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.modules.ai.llm import LlmError, LlmPort
from app.modules.ai.proposal import RESPONSE_SCHEMA, Propuesta
from app.modules.optimization.engine import ChannelInput, estimate_reach, optimize_rules_v1
from app.modules.organizations.domain import Industry
from app.modules.plans.domain import Plan

MAX_TOOL_TURNS = 4

SYSTEM = """Eres el estratega de marketing digital de AdaptAds para negocios de Perú.
Diseñas campañas en Meta (Facebook, Instagram y anuncios que abren WhatsApp).
Reglas:
- Usa las herramientas para fundamentar: primero el perfil del rubro, luego simula la distribución.
- Propón de 1 a 3 canales con porcentajes que sumen 100.
- Textos de anuncio en español peruano, claros, sin promesas exageradas ni datos inventados
  (precios, descuentos o direcciones solo si el usuario los dio). Máximo 125 caracteres cada uno.
- Público: edades 18–65 y ubicaciones concretas (ciudad o distritos si se mencionan).
- Sé breve en las justificaciones."""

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
                            "tipo_canal": {
                                "type": "STRING",
                                "enum": ["FACEBOOK", "INSTAGRAM", "WHATSAPP"],
                            },
                            "objetivo": {
                                "type": "STRING",
                                "enum": ["TRAFICO", "LEADS", "CONVERSIONES", "ALCANCE"],
                            },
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
        "description": "Personas alcanzadas aproximadas para un monto en un canal.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "tipo_canal": {"type": "STRING", "enum": ["FACEBOOK", "INSTAGRAM", "WHATSAPP"]},
                "monto": {"type": "NUMBER"},
            },
            "required": ["tipo_canal", "monto"],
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


class ProposalAgent:
    def __init__(
        self,
        llm: LlmPort,
        plan: Plan,
        industry: Industry | None,
        negocio: str,
        contexto: str | None = None,
    ) -> None:
        self._llm = llm
        self._plan = plan
        self._industry = industry
        self._negocio = negocio
        self._contexto = contexto  # perfil del negocio + diagnóstico (memoria del agente)

    # ---- herramientas (reutilizan el dominio existente) ----

    def _tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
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
                if c.get("tipo_canal") in ("FACEBOOK", "INSTAGRAM", "WHATSAPP")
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

    async def run(self) -> AgentOutcome:
        contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": self._prompt()}]}]
        calls = tin = tout = 0
        used: list[str] = []

        for _ in range(MAX_TOOL_TURNS):
            res = await self._llm.generate(system=SYSTEM, contents=contents, tools=TOOLS)
            calls, tin, tout = calls + 1, tin + res.input_tokens, tout + res.output_tokens
            fcs = res.function_calls
            if not fcs:
                break
            contents.append({"role": "model", "parts": res.parts})
            responses = []
            for fc in fcs:
                used.append(fc.get("name", "?"))
                try:
                    out = self._tool(fc.get("name", ""), fc.get("args") or {})
                except Exception as exc:  # noqa: BLE001 — se informa al modelo
                    out = {"error": str(exc)}
                responses.append({"functionResponse": {"name": fc.get("name"), "response": out}})
            contents.append({"role": "user", "parts": responses})

        contents.append(
            {"role": "user", "parts": [{"text": "Devuelve ahora la propuesta final en JSON."}]}
        )
        final = await self._llm.generate(
            system=SYSTEM,
            contents=contents,
            response_schema=RESPONSE_SCHEMA,
            max_output_tokens=1500,
        )
        calls, tin, tout = calls + 1, tin + final.input_tokens, tout + final.output_tokens
        try:
            propuesta = Propuesta.model_validate(json.loads(final.text))
        except Exception as exc:
            raise LlmError(f"Respuesta del modelo no válida: {exc}") from exc
        return AgentOutcome(propuesta, calls, tin, tout, used)
