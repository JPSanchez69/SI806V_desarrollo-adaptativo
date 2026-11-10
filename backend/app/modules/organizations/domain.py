from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class Industry:
    code: str
    name: str
    landing_template: str
    default_weights: dict[str, float] = field(default_factory=dict)


@dataclass
class Organization:
    id: UUID
    name: str
    industry_code: str | None
    currency: str
    timezone: str
    whatsapp_number: str | None
    created_at: datetime


@dataclass(frozen=True)
class OrgMembership:
    organization: Organization
    role: str  # OWNER | EDITOR | VIEWER

    @property
    def can_write(self) -> bool:
        return self.role in ("OWNER", "EDITOR")
