from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.organizations.domain import OrgMembership
from app.shared.types import Currency


class OrganizationCreate(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    industria: str = Field(default="generica", pattern=r"^[a-z0-9_]+$")
    moneda: Currency = "PEN"
    zona_horaria: str = Field(default="America/Lima", max_length=64)
    whatsapp: str | None = Field(default=None, pattern=r"^\+?[0-9]{8,15}$")


class OrganizationOut(BaseModel):
    id: UUID
    nombre: str
    industria: str | None
    moneda: str
    zona_horaria: str
    whatsapp: str | None
    rol: str

    @classmethod
    def from_membership(cls, m: OrgMembership) -> "OrganizationOut":
        o = m.organization
        return cls(
            id=o.id,
            nombre=o.name,
            industria=o.industry_code,
            moneda=o.currency,
            zona_horaria=o.timezone,
            whatsapp=o.whatsapp_number,
            rol=m.role,
        )


class IndustryOut(BaseModel):
    code: str
    nombre: str
    plantilla_landing: str
