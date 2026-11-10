"""Adaptadores en memoria de los puertos de persistencia (para pruebas sin BD)."""

import copy
from uuid import UUID

from app.modules.organizations.domain import Industry, Organization, OrgMembership
from app.modules.plans.domain import Channel, OptimizationRun, Plan

INDUSTRIES = {
    "generica": Industry(
        "generica", "Genérico", "generica", {"FACEBOOK": 0.4, "INSTAGRAM": 0.4, "WHATSAPP": 0.2}
    ),
    "restaurante": Industry(
        "restaurante",
        "Restaurantes",
        "restaurante",
        {"FACEBOOK": 0.3, "INSTAGRAM": 0.45, "WHATSAPP": 0.25},
    ),
}


class FakeOrganizationRepository:
    def __init__(self) -> None:
        self.orgs: dict[UUID, Organization] = {}
        self.members: dict[tuple[UUID, UUID], str] = {}

    async def list_industries(self) -> list[Industry]:
        return list(INDUSTRIES.values())

    async def get_industry(self, code: str) -> Industry | None:
        return INDUSTRIES.get(code)

    async def create(self, org: Organization, owner_id: UUID) -> None:
        self.orgs[org.id] = copy.deepcopy(org)
        self.members[(owner_id, org.id)] = "OWNER"

    async def list_for_user(self, user_id: UUID) -> list[OrgMembership]:
        return [
            OrgMembership(copy.deepcopy(self.orgs[o]), role)
            for (u, o), role in self.members.items()
            if u == user_id
        ]

    async def get_membership(self, user_id: UUID, org_id: UUID) -> OrgMembership | None:
        role = self.members.get((user_id, org_id))
        return OrgMembership(copy.deepcopy(self.orgs[org_id]), role) if role else None

    async def update(self, org: Organization) -> None:
        self.orgs[org.id] = copy.deepcopy(org)

    async def commit(self) -> None:
        pass


class FakePlanRepository:
    def __init__(self) -> None:
        self.plans: dict[UUID, Plan] = {}
        self.runs: list[OptimizationRun] = []

    async def get(self, org_id: UUID, plan_id: UUID) -> Plan | None:
        p = self.plans.get(plan_id)
        if p is None or p.organization_id != org_id or p.deleted_at is not None:
            return None
        return copy.deepcopy(p)

    async def search(self, org_id, estado, limit, offset):
        items = [
            p
            for p in self.plans.values()
            if p.organization_id == org_id
            and p.deleted_at is None
            and (not estado or p.estado == estado)
        ]
        items.sort(key=lambda p: p.created_at, reverse=True)
        return [copy.deepcopy(p) for p in items[offset : offset + limit]], len(items)

    async def add(self, plan: Plan) -> None:
        self.plans[plan.id] = copy.deepcopy(plan)

    async def update(self, plan: Plan) -> None:
        stored = self.plans[plan.id]
        channels = stored.channels
        self.plans[plan.id] = copy.deepcopy(plan)
        self.plans[plan.id].channels = channels

    async def add_channel(self, channel: Channel) -> None:
        self.plans[channel.plan_id].channels.append(copy.deepcopy(channel))

    async def update_channel(self, channel: Channel) -> None:
        chs = self.plans[channel.plan_id].channels
        for i, c in enumerate(chs):
            if c.id == channel.id:
                chs[i] = copy.deepcopy(channel)

    async def delete_channel(self, channel_id: UUID) -> None:
        for p in self.plans.values():
            p.channels = [c for c in p.channels if c.id != channel_id]

    async def add_run(self, run: OptimizationRun) -> None:
        self.runs.append(copy.deepcopy(run))

    async def latest_run(self, plan_id: UUID) -> OptimizationRun | None:
        runs = [r for r in self.runs if r.plan_id == plan_id]
        return copy.deepcopy(runs[-1]) if runs else None

    async def commit(self) -> None:
        pass


# ---------------------------------------------------------------------------
# Outbox, Meta
# ---------------------------------------------------------------------------

from app.modules.meta.graph import MetaApiError  # noqa: E402
from app.modules.meta.repository import MetaCampaign  # noqa: E402
from app.shared.events import DomainEvent  # noqa: E402


class FakeEventRepository:
    def __init__(self) -> None:
        self.events: dict[UUID, DomainEvent] = {}

    async def add(self, event: DomainEvent) -> None:
        from app.core.errors import ConflictError

        for e in self.events.values():
            if (
                e.type == event.type
                and e.aggregate_id == event.aggregate_id
                and e.status in ("PENDING", "DISPATCHED")
            ):
                raise ConflictError("Ya hay una operación igual en curso para este plan")
        self.events[event.id] = copy.deepcopy(event)

    async def get(self, event_id):
        e = self.events.get(event_id)
        return copy.deepcopy(e) if e else None

    async def mark_dispatched(self, event_id):
        self.events[event_id].status = "DISPATCHED"

    async def start_attempt(self, event_id):
        self.events[event_id].attempts += 1

    async def mark_done(self, event_id):
        self.events[event_id].status = "DONE"

    async def mark_failed(self, event_id, error, final):
        self.events[event_id].last_error = error
        if final:
            self.events[event_id].status = "FAILED"

    async def stale(self, limit):
        return []

    async def latest(self, aggregate_id, type_):
        evs = [e for e in self.events.values() if e.aggregate_id == aggregate_id]
        return copy.deepcopy(evs[-1]) if evs else None

    async def commit(self):
        pass


class FakeDispatcher:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.sent: list[DomainEvent] = []

    async def dispatch(self, event):
        self.sent.append(event)
        return self.ok


class FakeMetaCampaignRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, MetaCampaign] = {}

    async def list_for_plan(self, plan_id):
        return [copy.deepcopy(r) for r in self.rows.values() if r.plan_id == plan_id]

    async def save(self, row):
        if row.id is None:
            import uuid

            row.id = uuid.uuid4()
        self.rows[row.id] = copy.deepcopy(row)

    async def commit(self):
        pass


class FakeMetaAds:
    """Simula la Marketing API; `fail` = {tipo/objeto: MetaApiError} para forzar errores."""

    def __init__(self) -> None:
        self.campaigns: list[dict] = []
        self.adsets: list[dict] = []
        self.fail_adset_once: dict[str, MetaApiError] = {}

    async def create_campaign(self, ad_account, params):
        self.campaigns.append(params)
        return f"camp_{len(self.campaigns)}"

    async def create_adset(self, ad_account, params):
        for key, err in list(self.fail_adset_once.items()):
            if key in params["name"]:
                del self.fail_adset_once[key]
                raise err
        self.adsets.append(params)
        return f"adset_{len(self.adsets)}"
