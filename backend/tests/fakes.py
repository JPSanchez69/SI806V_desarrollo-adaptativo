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

    async def create_adcreative(self, ad_account, params):
        if not hasattr(self, "creatives"):
            self.creatives, self.ads, self.fail_ad_once = [], [], 0
        self.creatives.append(params)
        return f"creative_{len(self.creatives)}"

    async def create_ad(self, ad_account, params):
        if not hasattr(self, "ads"):
            self.creatives, self.ads, self.fail_ad_once = [], [], 0
        if getattr(self, "fail_ad_once", 0):
            self.fail_ad_once -= 1
            raise MetaApiError("Fallo temporal", code=2, transient=True)
        self.ads.append(params)
        return f"ad_{len(self.ads)}"

    # ---- activar / pausar ----
    async def update_status(self, object_id, status):
        if not hasattr(self, "status_calls"):
            self.status_calls = []
        err = getattr(self, "fail_status", None)
        if err is not None:
            self.fail_status = None
            raise err
        self.status_calls.append((object_id, status))

    # ---- ciclo adaptativo ----
    async def insights(self, ad_id, since, until):
        if not hasattr(self, "insights_by_ad"):
            self.insights_by_ad = {}
        return list(self.insights_by_ad.get(ad_id, []))

    async def update_adset_budget(self, adset_id, *, daily_minor=None, lifetime_minor=None):
        if not hasattr(self, "budgets"):
            self.budgets = {}
        self.budgets[adset_id] = {"daily": daily_minor, "lifetime": lifetime_minor}

    async def set_spend_cap(self, campaign_id, cap_minor):
        if not hasattr(self, "caps"):
            self.caps = {}
        err = getattr(self, "fail_cap", None)
        if err is not None:
            raise err
        self.caps[campaign_id] = cap_minor


# ---------------------------------------------------------------------------
# IA
# ---------------------------------------------------------------------------

from app.modules.ai.repository import AiProposal, AiUsage  # noqa: E402


class FakeLlm:
    """LLM guionado: devuelve en orden los LlmResult (o lanza las excepciones) de `script`."""

    model = "fake-gemini"

    def __init__(self, script=None) -> None:
        self.script = list(script or [])
        self.requests: list[dict] = []

    async def generate(
        self, *, system, contents, tools=None, response_schema=None, max_output_tokens=1024
    ):
        texto = " ".join(
            part.get("text", "") for c in contents for part in c.get("parts", []) if "text" in part
        )
        self.requests.append(
            {"tools": bool(tools), "schema": bool(response_schema), "system": system, "text": texto}
        )
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeAiRepository:
    def __init__(self) -> None:
        self.usage: list[AiUsage] = []
        self.proposals: dict[UUID, AiProposal] = {}

    async def add_usage(self, row):
        self.usage.append(copy.deepcopy(row))

    async def feature_spend_usd(self, feature):
        return float(sum(u.cost_usd for u in self.usage if u.feature == feature))

    async def feature_count(self, plan_id, feature):
        return sum(
            1
            for u in self.usage
            if u.plan_id == plan_id and u.feature == feature and u.status == "OK"
        )

    async def add_proposal(self, p):
        self.proposals[p.id] = copy.deepcopy(p)

    async def get_proposal(self, org_id, plan_id, pid):
        p = self.proposals.get(pid)
        ok = p and p.organization_id == org_id and p.plan_id == plan_id
        return copy.deepcopy(p) if ok else None

    async def latest_proposal(self, org_id, plan_id):
        ps = [p for p in self.proposals.values() if p.plan_id == plan_id]
        return copy.deepcopy(ps[-1]) if ps else None

    async def latest_applied(self, org_id, plan_id):
        ps = [p for p in self.proposals.values() if p.plan_id == plan_id and p.applied_at]
        return copy.deepcopy(ps[-1]) if ps else None

    async def find_cached(self, org_id, input_hash, ttl):
        for p in reversed(list(self.proposals.values())):
            if p.organization_id == org_id and p.input_hash == input_hash and p.source == "IA":
                return copy.deepcopy(p)
        return None

    async def mark_applied(self, pid):
        from app.shared.types import utcnow

        self.proposals[pid].applied_at = utcnow()

    async def usage_summary(self, org_id, desde, hasta):
        rows = [u for u in self.usage if u.organization_id == org_id]
        return {
            "totales": {
                "solicitudes": len(rows),
                "tokens_entrada": sum(u.input_tokens for u in rows),
                "tokens_salida": sum(u.output_tokens for u in rows),
                "costo_usd": sum(u.cost_usd for u in rows),
                "respaldos": sum(u.status == "FALLBACK" for u in rows),
            },
            "por_dia": [],
            "por_modelo": [],
        }

    async def commit(self):
        pass


# ---------------------------------------------------------------------------
# Agente (perfil + sesiones)
# ---------------------------------------------------------------------------

from app.modules.agent.repository import StoredProfile  # noqa: E402


class FakeAgentRepository:
    def __init__(self) -> None:
        self.profiles: dict[UUID, StoredProfile] = {}
        self.sessions: dict[UUID, object] = {}

    async def get_profile(self, org_id):
        st = self.profiles.get(org_id)
        return copy.deepcopy(st) if st else None

    async def save_profile(self, org_id, profile, completeness, user_id):
        prev = self.profiles.get(org_id)
        st = StoredProfile(copy.deepcopy(profile), (prev.version + 1) if prev else 1, completeness)
        self.profiles[org_id] = st
        return copy.deepcopy(st)

    async def add_session(self, s):
        self.sessions[s.id] = copy.deepcopy(s)

    async def get_session(self, org_id, session_id):
        s = self.sessions.get(session_id)
        return copy.deepcopy(s) if s and s.organization_id == org_id else None

    async def save_session(self, s):
        self.sessions[s.id] = copy.deepcopy(s)

    async def latest_diagnosis(self, org_id):
        ds = [
            s.diagnosis
            for s in self.sessions.values()
            if s.organization_id == org_id and s.diagnosis
        ]
        return ds[-1] if ds else None

    async def commit(self):
        pass


# ---------------------------------------------------------------------------
# Creativos e imágenes
# ---------------------------------------------------------------------------


class FakeCreativeRepository:
    def __init__(self) -> None:
        self.items: dict[UUID, object] = {}

    async def get(self, org_id, plan_id):
        c = self.items.get(plan_id)
        return copy.deepcopy(c) if c and c.organization_id == org_id else None

    async def save(self, c):
        self.items[c.plan_id] = copy.deepcopy(c)

    async def commit(self):
        pass


class FakeMetaImages:
    def __init__(self) -> None:
        self.uploads: list[tuple[str, int]] = []

    async def upload_image(self, ad_account, filename, data):
        self.uploads.append((filename, len(data)))
        return {"hash": f"hash{len(self.uploads)}", "url": f"https://cdn.test/{filename}"}


# ---------------------------------------------------------------------------
# Ciclo adaptativo
# ---------------------------------------------------------------------------


class FakeAdaptiveRepository:
    def __init__(self) -> None:
        self.insights: dict[tuple, object] = {}  # (plan, canal, variante, fecha, fuente) → fila
        self.decisions: list = []
        self.to_sync: list[tuple] = []

    async def upsert_insights(self, org_id, plan_id, rows, fuente, ad_ids=None):
        for r in rows:
            self.insights[(plan_id, r.tipo_canal, r.variante, r.fecha, fuente)] = r

    async def list_insights(self, plan_id, fuente):
        rows = [r for k, r in self.insights.items() if k[0] == plan_id and k[4] == fuente]
        return sorted(rows, key=lambda r: r.fecha)

    async def add_decisions(self, items):
        self.decisions.extend(items)

    async def list_decisions(self, plan_id, limit=100):
        out = [d for d in self.decisions if d.plan_id == plan_id]
        out.sort(key=lambda d: (d.dia, d.created_at), reverse=True)
        return out[:limit]

    async def clear_plan(self, plan_id):
        self.insights = {k: v for k, v in self.insights.items() if k[0] != plan_id}
        self.decisions = [d for d in self.decisions if d.plan_id != plan_id]

    async def plans_to_sync(self):
        return list(self.to_sync)

    async def commit(self):
        pass


# ---------------------------------------------------------------------------
# Landings
# ---------------------------------------------------------------------------


class FakePublisher:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.fail = False

    async def put(self, key, data, content_type):
        from app.modules.landings.storage import StorageError

        if self.fail:
            raise StorageError("R2 caído")
        self.objects[key] = (data, content_type)


class FakeTurnstile:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.tokens: list[str] = []

    async def verify(self, token, ip):
        self.tokens.append(token)
        return self.ok and bool(token)


class FakeLandingRepository:
    def __init__(self) -> None:
        self.landings: dict = {}
        self.leads: list = []

    async def by_intent(self, org_id, intent_key):
        return next(
            (
                copy.deepcopy(x)
                for x in self.landings.values()
                if x.organization_id == org_id and x.intent_key == intent_key
            ),
            None,
        )

    async def by_slug(self, slug):
        return next((copy.deepcopy(x) for x in self.landings.values() if x.slug == slug), None)

    async def get(self, org_id, landing_id):
        x = self.landings.get(landing_id)
        return copy.deepcopy(x) if x and x.organization_id == org_id else None

    async def save(self, landing):
        self.landings[landing.id] = copy.deepcopy(landing)

    async def add_lead(self, lead):
        self.leads.append(lead)

    async def list_leads(self, org_id, plan_id, landing_id=None):
        def es_del_plan(x):
            if not plan_id:
                return True
            if x.plan_id == plan_id:
                return True
            return x.plan_id is None and landing_id is not None and x.landing_id == landing_id

        return [x for x in self.leads if x.organization_id == org_id and es_del_plan(x)]

    async def leads_by_ad(self, plan_id):
        from app.modules.landings.repository import parse_utm_content

        out: dict = {}
        for x in self.leads:
            key = parse_utm_content(x.utm_content)
            if x.plan_id == plan_id and key:
                k = (key[0], key[1], x.created_at.date())
                out[k] = out.get(k, 0) + 1
        return out

    async def commit(self):
        pass


class FakeImageGen:
    """Simula Vertex: `puntajes` define la nota del crítico en cada intento."""

    def __init__(self, puntajes=(8,), fail=False) -> None:
        self.puntajes = list(puntajes)
        self.prompts: list[str] = []
        self.fail = fail

    async def generate(self, prompt):
        from app.modules.creatives.ai_images import ImageGenError

        if self.fail:
            raise ImageGenError("filtro de seguridad")
        self.prompts.append(prompt)
        return bytes([0xFF, 0xD8]) + f"img{len(self.prompts)}".encode(), "image/jpeg"

    async def critique(self, data, mime, contexto):
        n = self.puntajes.pop(0) if self.puntajes else 8
        return {
            "puntaje": n,
            "tiene_texto": n < 7,
            "problemas": [] if n >= 7 else ["tiene texto visible"],
            "_tokens": (1200, 60),
        }


class FakeMetaReader:
    """Estado real de objetos en Meta (effective_status)."""

    def __init__(self) -> None:
        self.estados: dict[str, str] = {}
        self.fail = False
        self.consultas: list[list[str]] = []

    async def effective_statuses(self, ids):
        self.consultas.append(list(ids))
        if self.fail:
            raise RuntimeError("Meta no responde")
        return {i: self.estados[i] for i in ids if i in self.estados}
