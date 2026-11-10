from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.security import CurrentUser, get_current_user
from app.modules.organizations.deps import get_org_repository
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import OrganizationOut

router = APIRouter(prefix="/me", tags=["perfil"])


class MeResponse(BaseModel):
    id: str
    email: str | None
    role: str
    organizaciones: list[OrganizationOut]


@router.get("", response_model=MeResponse, summary="Usuario autenticado y sus organizaciones")
async def read_me(
    user: CurrentUser = Depends(get_current_user),
    repo: OrganizationRepository = Depends(get_org_repository),
) -> MeResponse:
    memberships = await repo.list_for_user(UUID(user.id))
    return MeResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        organizaciones=[OrganizationOut.from_membership(m) for m in memberships],
    )
