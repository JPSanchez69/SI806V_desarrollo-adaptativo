"""Entrevista adaptativa (Descubrir) + Diagnóstico del agente.

Cada paso:
1. Interpreta lo que dijo el usuario: botón/número → directo; texto libre → el LLM extrae
   todos los datos que mencione (puede completar varias preguntas a la vez).
2. Actualiza el perfil del negocio (memoria versionada).
3. Si el perfil ya es suficiente (completitud ≥ umbral) o se llegó al máximo de preguntas,
   diagnostica; si no, hace la siguiente pregunta de mayor prioridad que siga faltando.
El costo de cada llamada al LLM queda en ai_usage (feature "entrevista"/"diagnostico").
"""

import asyncio
import json
import logging
import time
from typing import Any
from uuid import UUID

from app.core.config import Settings
from app.core.errors import InvalidStateError, NotFoundError, ValidationAppError
from app.modules.agent.campaign import (
    aplicar_respuesta_campana,
    pregunta_campana,
    siguiente_pregunta_campana,
)
from app.modules.agent.diagnosis import (
    DIAGNOSIS_SCHEMA,
    EXTRACTION_SCHEMA,
    SYSTEM_DIAGNOSTICO,
    SYSTEM_EXTRACCION,
    Diagnostico,
    diagnostico_por_reglas,
)
from app.modules.agent.profile import (
    MAX_PREGUNTAS,
    UMBRAL_COMPLETITUD,
    BusinessProfile,
    aplicar_respuesta,
    completitud,
    pregunta_por_id,
    siguiente_pregunta,
)
from app.modules.agent.repository import AgentRepository, AgentSession, StoredProfile
from app.modules.ai.llm import LlmPort, cost_usd
from app.modules.ai.repository import AiRepository, AiUsage
from app.modules.organizations.deps import OrgContext
from app.modules.plans.repository import PlanRepository
from app.shared.types import utcnow

log = logging.getLogger("adaptads.agent")


def _msg(rol: str, texto: str, **extra: Any) -> dict[str, Any]:
    return {"rol": rol, "texto": texto, "fecha": utcnow().isoformat(), **extra}


class InterviewService:
    def __init__(
        self,
        repo: AgentRepository,
        plans: PlanRepository,
        ai: AiRepository,
        llm: LlmPort | None,
        settings: Settings,
    ) -> None:
        self._repo = repo
        self._plans = plans
        self._ai = ai
        self._llm = llm
        self._s = settings

    # ---------- Perfil ----------

    async def profile(self, ctx: OrgContext) -> StoredProfile:
        stored = await self._repo.get_profile(ctx.org_id)
        if stored is None:
            p = BusinessProfile(descripcion=None)
            return StoredProfile(p, 0, completitud(p))
        return stored

    async def update_profile(self, ctx: OrgContext, data: BusinessProfile) -> StoredProfile:
        stored = await self._repo.save_profile(ctx.org_id, data, completitud(data), ctx.user_id)
        await self._repo.commit()
        return stored

    # ---------- LLM (con registro de uso y respaldo) ----------

    async def _llm_json(
        self, ctx: OrgContext, feature: str, system: str, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any] | None:
        if self._llm is None:
            return None
        usage = AiUsage(
            organization_id=ctx.org_id,
            user_id=ctx.user_id,
            feature=feature,
            model=self._llm.model,
            status="OK",
        )
        started = time.perf_counter()
        try:
            res = await asyncio.wait_for(
                self._llm.generate(
                    system=system,
                    contents=[{"role": "user", "parts": [{"text": prompt}]}],
                    response_schema=schema,
                    max_output_tokens=1200,
                ),
                timeout=self._s.ai_timeout_s,
            )
            usage.llm_calls, usage.input_tokens, usage.output_tokens = (
                1,
                res.input_tokens,
                res.output_tokens,
            )
            data = json.loads(res.text)
        except Exception as exc:  # noqa: BLE001 — se registra y se sigue con reglas
            log.warning("%s falló: %s", feature, exc)
            usage.status, usage.error, data = "FALLBACK", f"{type(exc).__name__}: {exc}"[:500], None
        usage.latency_ms = int((time.perf_counter() - started) * 1000)
        usage.cost_usd = cost_usd(self._s, usage.input_tokens, usage.output_tokens)
        await self._ai.add_usage(usage)
        return data

    async def _extract(
        self, ctx: OrgContext, perfil: BusinessProfile, texto: str, contexto: str
    ) -> list[str]:
        data = await self._llm_json(
            ctx,
            "entrevista",
            SYSTEM_EXTRACCION,
            f"Contexto: {contexto}\nPerfil actual:\n{perfil.resumen() or '(vacío)'}\n\n"
            f"Texto del dueño:\n{texto}",
            EXTRACTION_SCHEMA,
        )
        if not data:
            return []
        try:
            return perfil.merge(data)
        except Exception as exc:  # noqa: BLE001 — datos inválidos del LLM: se ignoran
            log.warning("extracción inválida: %s", exc)
            return []

    async def _diagnose(self, ctx: OrgContext, perfil: BusinessProfile) -> Diagnostico:
        data = await self._llm_json(
            ctx,
            "diagnostico",
            SYSTEM_DIAGNOSTICO,
            f"Perfil del negocio:\n{perfil.resumen()}\n\nDiagnostica y recomienda.",
            DIAGNOSIS_SCHEMA,
        )
        if data:
            try:
                return Diagnostico.model_validate({**data, "origen": "IA"})
            except Exception as exc:  # noqa: BLE001
                log.warning("diagnóstico inválido: %s", exc)
        return diagnostico_por_reglas(perfil)

    # ---------- Entrevista ----------

    async def _advance(
        self, ctx: OrgContext, s: AgentSession, perfil: BusinessProfile, force: bool = False
    ) -> None:
        comp = completitud(perfil)
        nxt = siguiente_pregunta(perfil, s.asked)
        listo = comp >= UMBRAL_COMPLETITUD or len(s.asked) >= MAX_PREGUNTAS
        if (nxt is None or listo) and not force and s.plan_id is None:
            # Plan nuevo con el asistente: presupuesto y duración de ESTA campaña.
            nxt = siguiente_pregunta_campana(s.campana, s.asked)
            listo = nxt is None
        if force or nxt is None or listo:
            diag = await self._diagnose(ctx, perfil)
            s.state, s.pending_question, s.diagnosis = "DIAGNOSTICADO", None, diag.model_dump()
            s.messages.append(_msg("agente", diag.resumen, tipo="diagnostico"))
        else:
            s.pending_question = nxt.to_dict()
            s.messages.append(_msg("agente", nxt.texto, tipo="pregunta", pregunta_id=nxt.id))
        await self._repo.save_profile(ctx.org_id, perfil, comp, ctx.user_id)
        await self._repo.save_session(s)
        await self._repo.commit()

    async def start(
        self, ctx: OrgContext, mensaje: str, plan_id: UUID | None
    ) -> tuple[AgentSession, float]:
        if plan_id is not None and await self._plans.get(ctx.org_id, plan_id) is None:
            raise NotFoundError("Plan inexistente")
        perfil = (await self.profile(ctx)).profile
        perfil.objetivo_texto = mensaje.strip()
        s = AgentSession(organization_id=ctx.org_id, plan_id=plan_id, created_by=ctx.user_id)
        s.messages.append(_msg("usuario", mensaje.strip()))
        cambios = await self._extract(ctx, perfil, mensaje, "Primer mensaje: qué quiere lograr")
        if cambios:
            s.messages.append(
                _msg(
                    "agente",
                    f"Entendido. Ya anoté {len(cambios)} dato(s) de tu negocio.",
                    tipo="info",
                )
            )
        await self._repo.add_session(s)
        await self._advance(ctx, s, perfil)
        return s, completitud(perfil)

    async def answer(
        self,
        ctx: OrgContext,
        session_id: UUID,
        pregunta_id: str | None,
        valor: Any,
        texto: str | None,
    ) -> tuple[AgentSession, float]:
        s = await self._repo.get_session(ctx.org_id, session_id)
        if s is None:
            raise NotFoundError()
        if s.state != "DESCUBRIR":
            raise InvalidStateError("La entrevista ya terminó; inicia una nueva")
        pid = pregunta_id or (s.pending_question or {}).get("id")
        perfil = (await self.profile(ctx)).profile
        pc = pregunta_campana(pid)
        if pc is not None:  # dato de la campaña, no del negocio
            s.messages.append(_msg("usuario", texto if texto else str(valor), pregunta_id=pc.id))
            if pc.id not in s.asked:
                s.asked.append(pc.id)
            aplicar_respuesta_campana(s.campana, pc, texto if texto else valor)
            await self._advance(ctx, s, perfil)
            return s, completitud(perfil)
        p = pregunta_por_id(pid) if pid else None
        if p is None:
            raise ValidationAppError("Pregunta desconocida")

        s.messages.append(_msg("usuario", texto if texto else str(valor), pregunta_id=p.id))
        if p.id not in s.asked:
            s.asked.append(p.id)
        if texto and texto.strip():
            cambios = await self._extract(ctx, perfil, texto, f"Respuesta a: {p.texto}")
            if perfil.get(p.campo) is None and p.tipo == "texto":
                perfil.set(p.campo, texto.strip()[:500])  # sin IA: se guarda tal cual
            elif not cambios and p.tipo != "texto":
                try:
                    aplicar_respuesta(perfil, p, texto.strip())
                except (ValueError, TypeError):
                    pass  # el usuario respondió algo no interpretable: se sigue
        else:
            try:
                aplicar_respuesta(perfil, p, valor)
            except (ValueError, TypeError) as exc:
                raise ValidationAppError(f"Respuesta inválida: {exc}") from exc
        await self._advance(ctx, s, perfil)
        return s, completitud(perfil)

    async def finish_now(self, ctx: OrgContext, session_id: UUID) -> tuple[AgentSession, float]:
        """El usuario prefiere no responder más: diagnostica con lo que hay."""
        s = await self._repo.get_session(ctx.org_id, session_id)
        if s is None:
            raise NotFoundError()
        perfil = (await self.profile(ctx)).profile
        if s.state == "DESCUBRIR":
            await self._advance(ctx, s, perfil, force=True)
        return s, completitud(perfil)

    async def get(self, ctx: OrgContext, session_id: UUID) -> tuple[AgentSession, float]:
        s = await self._repo.get_session(ctx.org_id, session_id)
        if s is None:
            raise NotFoundError()
        return s, completitud((await self.profile(ctx)).profile)
