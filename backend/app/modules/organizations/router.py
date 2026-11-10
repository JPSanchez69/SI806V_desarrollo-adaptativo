from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, status

from app.core.errors import ValidationAppError
from app.core.security import CurrentUser, get_current_user
from app.modules.organizations.deps import get_org_repository
from app.modules.organizations.domain import Organization, OrgMembership
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import IndustryOut, OrganizationCreate, OrganizationOut
from app.shared.types import utcnow

router = APIRouter(tags=["organizaciones"])


@router.get("/industrias", response_model=list[IndustryOut], summary="Catálogo de rubros")
async def list_industries(
    _: CurrentUser = Depends(get_current_user),
    repo: OrganizationRepository = Depends(get_org_repository),
) -> list[IndustryOut]:
    return [
        IndustryOut(code=i.code, nombre=i.name, plantilla_landing=i.landing_template)
        for i in await repo.list_industries()
    ]


@router.post(
    "/organizaciones",
    response_model=OrganizationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear organización (empresa o emprendedor); el creador queda como OWNER",
)
async def create_organization(
    body: OrganizationCreate,
    user: CurrentUser = Depends(get_current_user),
    repo: OrganizationRepository = Depends(get_org_repository),
) -> OrganizationOut:
    if await repo.get_industry(body.industria) is None:
        raise ValidationAppError(
            "Rubro desconocido", details=[{"field": "industria", "msg": "no existe"}]
        )
    org = Organization(
        id=uuid4(),
        name=body.nombre.strip(),
        industry_code=body.industria,
        currency=body.moneda,
        timezone=body.zona_horaria,
        whatsapp_number=body.whatsapp,
        created_at=utcnow(),
    )
    await repo.create(org, UUID(user.id))
    await repo.commit()
    return OrganizationOut.from_membership(OrgMembership(organization=org, role="OWNER"))


@router.get("/organizaciones", response_model=list[OrganizationOut], summary="Mis organizaciones")
async def list_my_organizations(
    user: CurrentUser = Depends(get_current_user),
    repo: OrganizationRepository = Depends(get_org_repository),
) -> list[OrganizationOut]:
    return [OrganizationOut.from_membership(m) for m in await repo.list_for_user(UUID(user.id))]
