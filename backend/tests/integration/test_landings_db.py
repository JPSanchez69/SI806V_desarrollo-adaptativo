"""Landings y contactos contra Postgres real (R2 y Turnstile simulados). Se revierte al final."""

import uuid
from contextlib import aclosing

import httpx
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import get_session
from app.main import create_app
from app.modules.landings.router import get_turnstile
from app.modules.landings.storage import get_landing_publisher
from tests.fakes import FakePublisher, FakeTurnstile
from tests.integration.test_db_flow import pytestmark  # noqa: F401


async def test_landing_y_contacto_en_supabase(db_session, settings, ec_key, make_token):
    from app.core.security import get_token_verifier
    from tests.conftest import StaticKeyVerifier

    user_id = str(uuid.uuid4())
    await db_session.execute(
        text(
            "insert into auth.users (id, aud, role, email) "
            "values (:id, 'authenticated', 'authenticated', :e)"
        ),
        {"id": user_id, "e": f"it-{user_id[:8]}@adaptads.test"},
    )
    settings.database_url = get_settings().database_url
    app = create_app(settings)
    publisher = FakePublisher()

    async def _session():
        yield db_session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_token_verifier] = lambda: StaticKeyVerifier(
        settings, ec_key.public_key()
    )
    app.dependency_overrides[get_landing_publisher] = lambda: publisher
    app.dependency_overrides[get_turnstile] = lambda: FakeTurnstile()
    h = {"Authorization": f"Bearer {make_token(sub=user_id)}"}
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    async with aclosing(c):
        await c.post(
            "/api/v1/organizaciones",
            json={"nombre": "IT Landing", "industria": "restaurante"},
            headers=h,
        )
        plan = await c.post(
            "/api/v1/planes",
            json={
                "nombre": "IT",
                "objetivo": "LEADS",
                "presupuesto_total": 300,
                "fecha_inicio": "2026-12-01",
                "fecha_fin": "2026-12-10",
                "descripcion_negocio": "Tortas personalizadas",
            },
            headers=h,
        )
        pid = plan.json()["id"]
        r = await c.post(f"/api/v1/planes/{pid}/landing", headers=h)
        assert r.status_code == 200, r.text
        landing = r.json()
        again = (await c.post(f"/api/v1/planes/{pid}/landing", headers=h)).json()
        assert again["url"] == landing["url"] and again["version"] == 2
        lead = await c.post(
            f"/api/v1/public/landings/{landing['slug']}/leads",
            data={
                "nombre": "Ana",
                "telefono": "987654321",
                "utm_campaign": pid,
                "utm_content": "INSTAGRAM-v1",
                "cf-turnstile-response": "tok",
            },
        )
        assert lead.status_code == 303, lead.text
        leads = (await c.get(f"/api/v1/planes/{pid}/leads", headers=h)).json()
        assert leads[0]["anuncio"] == "INSTAGRAM-v1"
        prev = (await c.get(f"/api/v1/planes/{pid}/creativos", headers=h)).json()
        assert prev["destino_tipo"] == "LANDING"
