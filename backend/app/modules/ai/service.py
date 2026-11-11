"""Casos de uso: proponer una campaña con IA y aplicarla al plan.

Garantías "sin saturación":
- Caché: misma entrada en 24 h → se reutiliza la propuesta (0 tokens).
- Límite por usuario (ai_rate_per_minute) → 429.
- Semáforo por instancia (ai_max_concurrency) → 503 si el LLM está ocupado.
- Timeout total (ai_timeout_s) y respaldo determinista (plantilla) si el modelo falla.
Cada solicitud queda registrada en ai_usage (tokens, costo, latencia, estado).
"""

import asyncio
import hashlib
import json
import logging
import time
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ServiceUnavailableError
from app.modules.agent.repository import AgentRepository
from app.modules.ai.agent import ProposalAgent
from app.modules.ai.llm import LlmPort, cost_usd
from app.modules.ai.proposal import Propuesta, plantilla
from app.modules.ai.repository import AiProposal, AiRepository, AiUsage
from app.modules.meta.graph import MetaSearchPort
from app.modules.organizations.deps import OrgContext
from app.modules.organizations.repository import OrganizationRepository
from app.modules.plans.domain import Channel, Plan
from app.modules.plans.repository import PlanRepository
from app.shared.ratelimit import SlidingWindowLimiter
from app.shared.types import utcnow

log = logging.getLogger("adaptads.ai")

FEATURE = "propuesta_campana"
CACHE_TTL = timedelta(hours=24)


class RateLimitedError(AppError):
    status_code = 429
    code = "RATE_LIMITED"


_semaphores: dict[int, asyncio.Semaphore] = {}
_limiters: dict[int, SlidingWindowLimiter] = {}


def _semaphore(n: int) -> asyncio.Semaphore:
    return _semaphores.setdefault(n, asyncio.Semaphore(n))


def _limiter(n: int) -> SlidingWindowLimiter:
    return _limiters.setdefault(n, SlidingWindowLimiter(n, 60))


class ProposalService:
    def __init__(
        self,
        plans: PlanRepository,
        orgs: OrganizationRepository,
        ai: AiRepository,
        llm: LlmPort | None,
        settings: Settings,
        agent_repo: AgentRepository | None = None,
        meta: MetaSearchPort | None = None,
    ) -> None:
        self._plans = plans
        self._orgs = orgs
        self._ai = ai
        self._llm = llm
        self._s = settings
        self._agent_repo = agent_repo
        self._meta = meta

    async def _contexto(self, org_id: UUID) -> tuple[str | None, int]:
        """Perfil del negocio + último diagnóstico → texto para el agente y versión (caché)."""
        if self._agent_repo is None:
            return None, 0
        stored = await self._agent_repo.get_profile(org_id)
        diag = await self._agent_repo.latest_diagnosis(org_id)
        partes = []
        if stored and stored.profile.resumen():
            partes.append("Perfil del negocio (entrevista):\n" + stored.profile.resumen())
        if diag:
            embudo = ", ".join(
                f"{f['fase']} {f['objetivo']} {f['porcentaje']}%" for f in diag.get("embudo", [])
            )
            partes.append(
                f"Diagnóstico previo: etapa {diag.get('etapa')}, objetivo de marketing "
                f"{diag.get('objetivo_marketing')}; embudo: {embudo}. {diag.get('resumen', '')}"
            )
        return ("\n\n".join(partes) or None), (stored.version if stored else 0)

    async def _plan(self, ctx: OrgContext, plan_id: UUID) -> Plan:
        plan = await self._plans.get(ctx.org_id, plan_id)
        if plan is None:
            raise NotFoundError()
        return plan

    @staticmethod
    def _input(ctx: OrgContext, plan: Plan, model: str) -> dict:
        return {
            "negocio": ctx.organization.name,
            "rubro": ctx.organization.industry_code,
            "descripcion": plan.descripcion_negocio,
            "objetivo": plan.objetivo,
            "presupuesto": str(plan.presupuesto_total),
            "moneda": plan.moneda,
            "fecha_inicio": plan.fecha_inicio.isoformat(),
            "fecha_fin": plan.fecha_fin.isoformat(),
            "modelo": model,
        }

    async def latest(self, ctx: OrgContext, plan_id: UUID) -> AiProposal | None:
        await self._plan(ctx, plan_id)
        return await self._ai.latest_proposal(ctx.org_id, plan_id)

    async def propose(self, ctx: OrgContext, plan_id: UUID) -> AiProposal:
        plan = await self._plan(ctx, plan_id)
        model = self._llm.model if self._llm else "plantilla"
        data = self._input(ctx, plan, model)
        contexto, perfil_version = await self._contexto(ctx.org_id)
        data["perfil_version"] = perfil_version  # perfil nuevo → no reutilizar caché vieja
        input_hash = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        usage = AiUsage(
            organization_id=ctx.org_id,
            user_id=ctx.user_id,
            plan_id=plan.id,
            feature=FEATURE,
            model=model,
            status="OK",
        )

        cached = await self._ai.find_cached(ctx.org_id, input_hash, CACHE_TTL)
        if cached is not None:
            usage.status = "CACHE"
            await self._ai.add_usage(usage)
            await self._ai.commit()
            return cached

        wait = _limiter(self._s.ai_rate_per_minute).check(ctx.user.id)
        if wait is not None:
            raise RateLimitedError(f"Límite de propuestas por minuto; espera {int(wait)} s")

        industry = (
            await self._orgs.get_industry(ctx.organization.industry_code)
            if ctx.organization.industry_code
            else None
        )
        started = time.perf_counter()
        source, propuesta = "IA", None
        if self._llm is not None:
            sem = _semaphore(self._s.ai_max_concurrency)
            try:
                await asyncio.wait_for(sem.acquire(), timeout=10)
            except TimeoutError as exc:
                raise ServiceUnavailableError("El asistente está ocupado; reintenta") from exc
            try:
                agent = ProposalAgent(
                    self._llm,
                    plan,
                    industry,
                    ctx.organization.name,
                    contexto=contexto,
                    meta=self._meta,
                    ad_account=self._s.meta_ad_account_id,
                    country=self._s.meta_country,
                )
                out = await asyncio.wait_for(agent.run(), timeout=self._s.ai_timeout_s)
                propuesta = out.propuesta
                usage.llm_calls = out.llm_calls
                usage.input_tokens = out.input_tokens
                usage.output_tokens = out.output_tokens
            except Exception as exc:  # noqa: BLE001 — se registra y se usa el respaldo
                log.warning("agente falló (%s): %s", type(exc).__name__, exc)
                usage.status, usage.error = "FALLBACK", f"{type(exc).__name__}: {exc}"[:500]
            finally:
                sem.release()
        else:
            usage.status, usage.error = "FALLBACK", "IA no configurada"

        if propuesta is None:
            source = "PLANTILLA"
            propuesta = plantilla(
                negocio=ctx.organization.name,
                objetivo=plan.objetivo,
                industry_code=industry.code if industry else None,
                weights=industry.default_weights if industry else None,
            )
        usage.latency_ms = int((time.perf_counter() - started) * 1000)
        usage.cost_usd = cost_usd(self._s, usage.input_tokens, usage.output_tokens)

        proposal = AiProposal(
            organization_id=ctx.org_id,
            plan_id=plan.id,
            input_hash=input_hash,
            input=data,
            output=propuesta.model_dump(),
            source=source,
            model=model if source == "IA" else "plantilla",
            created_by=ctx.user_id,
        )
        await self._ai.add_proposal(proposal)
        await self._ai.add_usage(usage)
        await self._ai.commit()
        return proposal

    async def apply(self, ctx: OrgContext, plan_id: UUID, proposal_id: UUID) -> Plan:
        """Deja los canales del plan exactamente como la propuesta (montos con Σ = total)."""
        plan = await self._plan(ctx, plan_id)
        plan.ensure_editable()
        proposal = await self._ai.get_proposal(ctx.org_id, plan.id, proposal_id)
        if proposal is None:
            raise NotFoundError()
        propuesta = Propuesta.model_validate(proposal.output)
        montos = propuesta.montos(plan.presupuesto_total)
        objetivo = {c.tipo_canal: c.objetivo for c in propuesta.canales}
        now = utcnow()

        existing = {c.tipo_canal: c for c in plan.channels}
        # Orden seguro para el trigger Σ ≤ total: borrar → bajar → subir/crear.
        for tipo, ch in list(existing.items()):
            if tipo not in montos:
                await self._plans.delete_channel(ch.id)
                del existing[tipo]
        cambios = sorted(
            montos.items(),
            key=lambda kv: (
                kv[1] - (existing[kv[0]].presupuesto_asignado if kv[0] in existing else 0)
            ),
        )
        for tipo, monto in cambios:
            if tipo in existing:
                ch = existing[tipo]
                ch.presupuesto_asignado, ch.objetivo, ch.updated_at = monto, objetivo[tipo], now
                ch.alcance_estimado = None
                await self._plans.update_channel(ch)
            else:
                ch = Channel(
                    id=uuid4(),
                    plan_id=plan.id,
                    tipo_canal=tipo,
                    objetivo=objetivo[tipo],
                    budget_type="LIFETIME",
                    presupuesto_asignado=Decimal(monto),
                    alcance_estimado=None,
                    created_at=now,
                    updated_at=now,
                )
                await self._plans.add_channel(ch)
                existing[tipo] = ch
        plan.channels = list(existing.values())
        plan.invalidate_optimization()
        plan.updated_at = now
        await self._plans.update(plan)
        await self._ai.mark_applied(proposal.id)
        await self._plans.commit()
        return plan
