"""Resolución de la organización activa a partir del usuario y la cabecera X-Organization-Id.

Regla de seguridad: el organization_id SIEMPRE sale de la membresía del usuario, nunca del body.
"""

from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.errors import ForbiddenError, ValidationAppError
from app.core.security import CurrentUser, get_current_user
from app.modules.organizations.domain import Organization
from app.modules.organizations.repository import (
    OrganizationRepository,
    SqlOrganizationRepository,
)


def get_org_repository(session: AsyncSession = Depends(get_session)) -> OrganizationRepository:
    return SqlOrganizationRepository(session)


@dataclass(frozen=True)
class OrgContext:
    user: CurrentUser
    organization: Organization
    role: str

    @property
    def org_id(self) -> UUID:
        return self.organization.id

    @property
    def user_id(self) -> UUID:
        return UUID(self.user.id)

    def require_write(self) -> None:
        if self.role not in ("OWNER", "EDITOR"):
            raise ForbiddenError("Tu rol no permite modificar datos")


async def get_org_context(
    user: CurrentUser = Depends(get_current_user),
    x_organization_id: UUID | None = Header(default=None, alias="X-Organization-Id"),
    repo: OrganizationRepository = Depends(get_org_repository),
) -> OrgContext:
    user_id = UUID(user.id)
    if x_organization_id is not None:
        membership = await repo.get_membership(user_id, x_organization_id)
        if membership is None:
            raise ForbiddenError("No perteneces a esta organización")
    else:
        memberships = await repo.list_for_user(user_id)
        if not memberships:
            raise ForbiddenError(
                "Crea una organización primero (POST /api/v1/organizaciones)",
                reason="NO_ORGANIZATION",
            )
        if len(memberships) > 1:
            raise ValidationAppError("Envía la cabecera X-Organization-Id")
        membership = memberships[0]
    return OrgContext(user=user, organization=membership.organization, role=membership.role)


async def get_writable_org_context(ctx: OrgContext = Depends(get_org_context)) -> OrgContext:
    ctx.require_write()
    return ctx
