from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy import update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import translate_db_errors
from app.modules.organizations.domain import Industry, Organization, OrgMembership
from app.shared.models import IndustryModel, MembershipModel, OrganizationModel


class OrganizationRepository(Protocol):
    """Puerto de persistencia de organizaciones (hexagonal)."""

    async def list_industries(self) -> list[Industry]: ...
    async def get_industry(self, code: str) -> Industry | None: ...
    async def create(self, org: Organization, owner_id: UUID) -> None: ...
    async def list_for_user(self, user_id: UUID) -> list[OrgMembership]: ...
    async def get_membership(self, user_id: UUID, org_id: UUID) -> OrgMembership | None: ...
    async def update(self, org: Organization) -> None: ...
    async def commit(self) -> None: ...


def _industry(m: IndustryModel) -> Industry:
    return Industry(
        code=m.code,
        name=m.name,
        landing_template=m.landing_template,
        default_weights={k: float(v) for k, v in (m.default_weights or {}).items()},
    )


class SqlOrganizationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def list_industries(self) -> list[Industry]:
        rows = await self._s.scalars(select(IndustryModel).order_by(IndustryModel.name))
        return [_industry(m) for m in rows]

    async def get_industry(self, code: str) -> Industry | None:
        m = await self._s.scalar(select(IndustryModel).where(IndustryModel.code == code))
        return _industry(m) if m else None

    async def create(self, org: Organization, owner_id: UUID) -> None:
        industry_id = None
        if org.industry_code:
            industry_id = await self._s.scalar(
                select(IndustryModel.id).where(IndustryModel.code == org.industry_code)
            )
        self._s.add(
            OrganizationModel(
                id=org.id,
                name=org.name,
                industry_id=industry_id,
                currency=org.currency,
                timezone=org.timezone,
                whatsapp_number=org.whatsapp_number,
                created_at=org.created_at,
                updated_at=org.created_at,
            )
        )
        await self._s.flush()  # la membresía referencia a la organización
        self._s.add(
            MembershipModel(
                user_id=owner_id, organization_id=org.id, role="OWNER", created_at=org.created_at
            )
        )

    def _membership_query(self, user_id: UUID):
        return (
            select(OrganizationModel, MembershipModel.role, IndustryModel.code)
            .join(MembershipModel, MembershipModel.organization_id == OrganizationModel.id)
            .outerjoin(IndustryModel, IndustryModel.id == OrganizationModel.industry_id)
            .where(MembershipModel.user_id == user_id)
        )

    @staticmethod
    def _to_membership(org: OrganizationModel, role: str, code: str | None) -> OrgMembership:
        return OrgMembership(
            organization=Organization(
                id=org.id,
                name=org.name,
                industry_code=code,
                currency=org.currency,
                timezone=org.timezone,
                whatsapp_number=org.whatsapp_number,
                created_at=org.created_at,
            ),
            role=role,
        )

    async def list_for_user(self, user_id: UUID) -> list[OrgMembership]:
        rows = await self._s.execute(
            self._membership_query(user_id).order_by(OrganizationModel.created_at)
        )
        return [self._to_membership(*r) for r in rows.all()]

    async def get_membership(self, user_id: UUID, org_id: UUID) -> OrgMembership | None:
        row = (
            await self._s.execute(
                self._membership_query(user_id).where(OrganizationModel.id == org_id)
            )
        ).first()
        return self._to_membership(*row) if row else None

    async def update(self, org: Organization) -> None:
        industry_id = None
        if org.industry_code:
            industry_id = await self._s.scalar(
                select(IndustryModel.id).where(IndustryModel.code == org.industry_code)
            )
        async with translate_db_errors():
            await self._s.execute(
                sa_update(OrganizationModel)
                .where(OrganizationModel.id == org.id)
                .values(
                    name=org.name,
                    industry_id=industry_id,
                    currency=org.currency,
                    timezone=org.timezone,
                    whatsapp_number=org.whatsapp_number,
                )
            )

    async def commit(self) -> None:
        async with translate_db_errors():
            await self._s.commit()
