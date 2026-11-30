"""El asistente crea el plan COMPLETO al terminar la entrevista (no un formulario vacío).

Pasos: plan (nombre, objetivo, descripción, presupuesto, fechas) → propuesta del agente con
autocrítica (público real, canales, textos) → aplicar → optimizar → OPTIMIZADO, listo para
revisar y lanzar. Es idempotente: si la sesión ya creó su plan, devuelve ese mismo.
"""

import logging
from dataclasses import dataclass, field
from uuid import UUID

from app.core.errors import AppError, InvalidStateError, NotFoundError
from app.modules.agent.campaign import resolver_campana
from app.modules.agent.diagnosis import Diagnostico
from app.modules.agent.repository import AgentRepository
from app.modules.ai.service import ProposalService
from app.modules.organizations.deps import OrgContext
from app.modules.plans.domain import Plan
from app.modules.plans.schemas import PlanIn
from app.modules.plans.service import PlanService

log = logging.getLogger("adaptads.agent")

NOMBRE_OBJETIVO = {
    "TRAFICO": "Más visitas",
    "LEADS": "Más contactos",
    "CONVERSIONES": "Más ventas",
    "ALCANCE": "Darse a conocer",
}


@dataclass
class PlanCreado:
    plan: Plan
    supuestos: list[str] = field(default_factory=list)
    pendientes: list[str] = field(default_factory=list)  # lo que no se pudo completar
    nuevo: bool = True


class PlanFromSessionService:
    def __init__(
        self, repo: AgentRepository, plans: PlanService, proposals: ProposalService
    ) -> None:
        self._repo = repo
        self._plans = plans
        self._props = proposals

    async def crear(self, ctx: OrgContext, session_id: UUID) -> PlanCreado:
        s = await self._repo.get_session(ctx.org_id, session_id)
        if s is None:
            raise NotFoundError()
        if s.plan_id is not None:  # idempotente
            return PlanCreado(await self._plans.get(ctx, s.plan_id), nuevo=False)
        if s.state != "DIAGNOSTICADO" or not s.diagnosis:
            raise InvalidStateError("Termina la entrevista antes de crear el plan")
        diag = Diagnostico.model_validate(s.diagnosis)
        stored = await self._repo.get_profile(ctx.org_id)
        perfil = stored.profile if stored else None
        camp = resolver_campana(s.campana, diag.presupuesto_minimo_diario_pen)
        descripcion = (perfil.descripcion if perfil else None) or (
            perfil.objetivo_texto if perfil else None
        )
        plan = await self._plans.create(
            ctx,
            PlanIn(
                nombre=f"{NOMBRE_OBJETIVO.get(diag.objetivo_plan, 'Campaña')} — "
                f"{ctx.organization.name}"[:120],
                objetivo=diag.objetivo_plan,
                presupuesto_total=camp.presupuesto,
                fecha_inicio=camp.fecha_inicio,
                fecha_fin=camp.fecha_fin,
                descripcion_negocio=(descripcion or diag.resumen)[:2000],
            ),
        )
        # Guardar el vínculo apenas existe el plan: un reintento no crea otro.
        s.plan_id = plan.id
        await self._repo.save_session(s)
        await self._repo.commit()

        out = PlanCreado(plan, supuestos=list(camp.supuestos))
        try:
            prop = await self._props.propose(ctx, plan.id)
            await self._props.apply(ctx, plan.id, prop.id)
            if prop.source != "IA":
                out.pendientes.append(
                    "La IA no respondió a tiempo: se usó una propuesta base. Toca "
                    '"Mejorar propuesta" para textos personalizados.'
                )
        except AppError as exc:
            log.warning("propuesta al crear plan desde sesión: %s", exc)
            out.pendientes.append("No se pudo generar la propuesta: genérala desde el plan.")
            out.plan = await self._plans.get(ctx, plan.id)
            return out
        try:
            out.plan, _ = await self._plans.optimize(ctx, plan.id, "APLICAR")
        except AppError as exc:
            log.warning("optimizar al crear plan desde sesión: %s", exc)
            out.pendientes.append(f"Falta optimizar el presupuesto: {exc}")
            out.plan = await self._plans.get(ctx, plan.id)
        return out
