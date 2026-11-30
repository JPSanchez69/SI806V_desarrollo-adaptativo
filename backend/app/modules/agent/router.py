from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.modules.agent.deps import get_agent_repository
from app.modules.agent.diagnosis import Diagnostico
from app.modules.agent.plan_creation import PlanFromSessionService
from app.modules.agent.profile import BusinessProfile
from app.modules.agent.repository import AgentRepository, AgentSession
from app.modules.agent.service import InterviewService
from app.modules.ai.llm import LlmPort
from app.modules.ai.repository import AiRepository
from app.modules.ai.router import get_ai_repository, get_llm, get_proposal_service
from app.modules.ai.service import ProposalService
from app.modules.organizations.deps import OrgContext, get_org_context, get_writable_org_context
from app.modules.plans.repository import PlanRepository
from app.modules.plans.router import get_plan_repository, get_plan_service
from app.modules.plans.schemas import PlanOut
from app.modules.plans.service import PlanService

router = APIRouter(tags=["agente"])


def get_interview_service(
    repo: AgentRepository = Depends(get_agent_repository),
    plans: PlanRepository = Depends(get_plan_repository),
    ai: AiRepository = Depends(get_ai_repository),
    llm: LlmPort | None = Depends(get_llm),
    settings: Settings = Depends(get_settings),
) -> InterviewService:
    return InterviewService(repo, plans, ai, llm, settings)


# ---------- Perfil del negocio ----------


class ProfileOut(BaseModel):
    perfil: BusinessProfile
    completitud: float
    version: int
    resumen: str
    actualizado: datetime | None


@router.get("/perfil-negocio", response_model=ProfileOut, summary="Perfil del negocio")
async def get_profile(
    ctx: OrgContext = Depends(get_org_context),
    svc: InterviewService = Depends(get_interview_service),
) -> ProfileOut:
    st = await svc.profile(ctx)
    return ProfileOut(
        perfil=st.profile,
        completitud=st.completeness,
        version=st.version,
        resumen=st.profile.resumen(),
        actualizado=st.updated_at,
    )


@router.put("/perfil-negocio", response_model=ProfileOut, summary="Editar el perfil del negocio")
async def put_profile(
    body: BusinessProfile,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: InterviewService = Depends(get_interview_service),
) -> ProfileOut:
    st = await svc.update_profile(ctx, body)
    return ProfileOut(
        perfil=st.profile,
        completitud=st.completeness,
        version=st.version,
        resumen=st.profile.resumen(),
        actualizado=st.updated_at,
    )


# ---------- Entrevista ----------


class StartIn(BaseModel):
    mensaje: str = Field(min_length=3, max_length=1500)
    plan_id: UUID | None = None


class AnswerIn(BaseModel):
    pregunta_id: str | None = None
    valor: Any = None  # respuesta de botón / número
    texto: str | None = Field(default=None, max_length=1500)  # respuesta libre


class SessionOut(BaseModel):
    id: UUID
    estado: str
    plan_id: UUID | None
    mensajes: list[dict[str, Any]]
    pregunta: dict[str, Any] | None
    diagnostico: Diagnostico | None
    completitud: float
    preguntas_hechas: int

    @classmethod
    def of(cls, s: AgentSession, comp: float) -> "SessionOut":
        return cls(
            id=s.id,
            estado=s.state,
            plan_id=s.plan_id,
            mensajes=s.messages,
            pregunta=s.pending_question,
            diagnostico=Diagnostico.model_validate(s.diagnosis) if s.diagnosis else None,
            completitud=comp,
            preguntas_hechas=len(s.asked),
        )


@router.post(
    "/agente/sesiones",
    response_model=SessionOut,
    status_code=201,
    summary="Iniciar entrevista: el usuario cuenta qué quiere lograr (aunque sea vago)",
)
async def start_session(
    body: StartIn,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: InterviewService = Depends(get_interview_service),
) -> SessionOut:
    return SessionOut.of(*await svc.start(ctx, body.mensaje, body.plan_id))


@router.post(
    "/agente/sesiones/{session_id}/respuestas",
    response_model=SessionOut,
    summary="Responder la pregunta pendiente (botón, número o texto libre)",
)
async def answer(
    session_id: UUID,
    body: AnswerIn,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: InterviewService = Depends(get_interview_service),
) -> SessionOut:
    return SessionOut.of(
        *await svc.answer(ctx, session_id, body.pregunta_id, body.valor, body.texto)
    )


@router.post(
    "/agente/sesiones/{session_id}/finalizar",
    response_model=SessionOut,
    summary="Terminar las preguntas y diagnosticar con lo que se sabe",
)
async def finish(
    session_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: InterviewService = Depends(get_interview_service),
) -> SessionOut:
    return SessionOut.of(*await svc.finish_now(ctx, session_id))


@router.get("/agente/sesiones/{session_id}", response_model=SessionOut, summary="Ver sesión")
async def get_session_(
    session_id: UUID,
    ctx: OrgContext = Depends(get_org_context),
    svc: InterviewService = Depends(get_interview_service),
) -> SessionOut:
    return SessionOut.of(*await svc.get(ctx, session_id))


# ---------- Crear el plan completo desde la entrevista ----------


class PlanDesdeSesionOut(BaseModel):
    plan: PlanOut
    supuestos: list[str]  # valores que propuso el agente (presupuesto, fechas…)
    pendientes: list[str]  # lo que no se pudo completar automáticamente
    nuevo: bool


def get_plan_from_session_service(
    repo: AgentRepository = Depends(get_agent_repository),
    plans: PlanService = Depends(get_plan_service),
    proposals: ProposalService = Depends(get_proposal_service),
) -> PlanFromSessionService:
    return PlanFromSessionService(repo, plans, proposals)


@router.post(
    "/agente/sesiones/{session_id}/crear-plan",
    response_model=PlanDesdeSesionOut,
    summary="Crear el plan COMPLETO desde la entrevista (propuesta aplicada y optimizado)",
    responses={409: {"description": "La entrevista aún no terminó"}},
)
async def create_plan_from_session(
    session_id: UUID,
    ctx: OrgContext = Depends(get_writable_org_context),
    svc: PlanFromSessionService = Depends(get_plan_from_session_service),
) -> PlanDesdeSesionOut:
    r = await svc.crear(ctx, session_id)
    return PlanDesdeSesionOut(
        plan=PlanOut.full(r.plan), supuestos=r.supuestos, pendientes=r.pendientes, nuevo=r.nuevo
    )
