"""Ciclo adaptativo contra Postgres real: demo simulada y sincronización de un plan real.

Solo con RUN_DB_TESTS=1 (ver test_db_flow.py). Todo se revierte al final.
"""

import uuid
from contextlib import aclosing
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

import httpx
from sqlalchemy import text

from app.core.database import get_session
from app.main import create_app
from app.modules.adaptive.repository import SqlAdaptiveRepository
from app.modules.adaptive.service import AdaptiveService
from app.modules.agent.repository import SqlAgentRepository
from app.modules.meta.repository import MetaCampaign, SqlMetaCampaignRepository
from app.modules.plans.repository import SqlPlanRepository
from tests.fakes import FakeMetaAds
from tests.integration.test_db_flow import pytestmark  # noqa: F401


async def _cliente(db_session, settings, ec_key, make_token):
    from app.core.security import get_token_verifier
    from tests.conftest import StaticKeyVerifier

    user_id = str(uuid.uuid4())
    await db_session.execute(
        text(
            "insert into auth.users (id, aud, role, email) "
            "values (:id, 'authenticated', 'authenticated', :email)"
        ),
        {"id": user_id, "email": f"it-{user_id[:8]}@adaptads.test"},
    )
    app = create_app()
    app.dependency_overrides[get_token_verifier] = lambda: StaticKeyVerifier(
        settings, ec_key.public_key()
    )

    async def _session():
        yield db_session

    app.dependency_overrides[get_session] = _session
    h = {"Authorization": f"Bearer {make_token(sub=user_id)}"}
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    org = await c.post(
        "/api/v1/organizaciones", json={"nombre": "IT Adapt", "industria": "restaurante"}, headers=h
    )
    assert org.status_code == 201, org.text
    return c, h, org.json()["id"]


async def test_demo_simulada_en_supabase(db_session, settings, ec_key, make_token):
    c, h, _ = await _cliente(db_session, settings, ec_key, make_token)
    async with aclosing(c):
        r = await c.post("/api/v1/planes/demo", headers=h)
        assert r.status_code == 201, r.text
        demo = r.json()
        assert demo["es_demo"] is True
        assert (await c.post("/api/v1/planes/demo", headers=h)).json()["id"] == demo["id"]
        decs = (await c.get(f"/api/v1/planes/{demo['id']}/decisiones", headers=h)).json()
        assert {"REDISTRIBUIR", "PAUSAR_VARIANTE", "APRENDIZAJE"} <= {d["tipo"] for d in decs}
        res = (await c.get(f"/api/v1/planes/{demo['id']}/resultados", headers=h)).json()
        assert res["simulado"] is True and len(res["dias"]) == 14
        n = await db_session.scalar(
            text("select count(*) from ad_insights where plan_id = :p and fuente = 'REAL'"),
            {"p": demo["id"]},
        )
        assert n == 0  # la demo nunca escribe métricas reales


async def test_sync_plan_real_en_supabase(db_session, settings, ec_key, make_token):
    c, h, org_id = await _cliente(db_session, settings, ec_key, make_token)
    hoy = date(2026, 12, 10)
    async with aclosing(c):
        plan = await c.post(
            "/api/v1/planes",
            json={
                "nombre": "IT Real",
                "objetivo": "LEADS",
                "presupuesto_total": 600,
                "fecha_inicio": "2026-12-01",
                "fecha_fin": "2026-12-24",
            },
            headers=h,
        )
        pid = UUID(plan.json()["id"])
        for tipo in ("FACEBOOK", "INSTAGRAM"):
            r = await c.post(
                f"/api/v1/planes/{pid}/canales",
                json={"tipo_canal": tipo, "presupuesto_asignado": 300},
                headers=h,
            )
            assert r.status_code == 201, r.text

    plans = SqlPlanRepository(db_session)
    p = await plans.get(UUID(org_id), pid)
    p.estado = "ACTIVO"
    await plans.update(p)
    metas = SqlMetaCampaignRepository(db_session)
    for i, ch in enumerate(p.channels, start=1):
        await metas.save(
            MetaCampaign(
                plan_id=pid,
                channel_id=ch.id,
                meta_campaign_id=f"camp_{i}",
                meta_adset_id=f"adset_{i}",
                meta_ads=[{"variante": 1, "creative_id": "c", "ad_id": f"ad_{i}"}],
                status="ACTIVE",
            )
        )

    def raw(leads):
        return [
            {
                "date_start": (hoy - timedelta(days=d)).isoformat(),
                "impressions": "3000",
                "clicks": "40",
                "spend": "30",
                "actions": [{"action_type": "lead", "value": str(leads)}],
            }
            for d in range(6)
        ]

    ads = FakeMetaAds()
    ads.insights_by_ad = {"ad_1": raw(15), "ad_2": raw(2)}
    svc = AdaptiveService(
        plans, metas, SqlAdaptiveRepository(db_session), ads, SqlAgentRepository(db_session), hoy
    )
    out = await svc.sync_plan(UUID(org_id), pid)
    assert any(d.tipo == "REDISTRIBUIR" and d.aplicada for d in out)
    # El trigger Σ canales ≤ total aceptó los cambios (primero baja, luego sube).
    total = await db_session.scalar(
        text("select sum(presupuesto_asignado) from plan_channels where plan_id = :p"),
        {"p": pid},
    )
    assert Decimal(total) == Decimal("600.00")
    filas = await db_session.scalar(
        text("select count(*) from ad_insights where plan_id = :p and fuente = 'REAL'"),
        {"p": pid},
    )
    assert filas == 12
