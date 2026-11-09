from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.security import CurrentUser, get_current_user

router = APIRouter(prefix="/me", tags=["perfil"])


class MeResponse(BaseModel):
    id: str
    email: str | None
    role: str


@router.get("", response_model=MeResponse, summary="Usuario autenticado")
async def read_me(user: CurrentUser = Depends(get_current_user)) -> MeResponse:
    # Semana 2: incluir organizaciones del usuario (tabla memberships).
    return MeResponse(id=user.id, email=user.email, role=user.role)
