"""Flujo completo contra Postgres real (Supabase) con los repositorios SQL.

Se ejecuta solo con RUN_DB_TESTS=1 y DATABASE_URL configurada (backend/.env).
Todo ocurre dentro de una transacción externa que se revierte al final: no deja datos.
"""

import os
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.database import get_session
from app.main import create_app
from app.modules.organizations.deps import get_org_repository
from app.modules.plans.router import get_plan_repository

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS") != "1" or not get_settings().database_url,
    reason="RUN_DB_TESTS=1 y DATABASE_URL requeridos",
)


@pytest.fixture
async def db_session():
    engine = create_async_engine(
        get_settings().database_url,
        poolclass=NullPool,
        connect_args={
            "statement_cache_size": 0,
            "prepared_statement_name_func": lambda: f"__asyncpg_{uuid.uuid4()}__",
        },
    )
    async with engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()
    await engine.dispose()


async def test_flujo_completo_contra_supabase(db_session, settings, ec_key, make_token):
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
    # Asegura que se usan los repos SQL reales (no los fakes del conftest).
    app.dependency_overrides.pop(get_org_repository, None)
    app.dependency_overrides.pop(get_plan_repository, None)

    h = {"Authorization": f"Bearer {make_token(sub=user_id)}"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        org = await c.post(
            "/api/v1/organizaciones",
            json={"nombre": "IT Org", "industria": "restaurante"},
            headers=h,
        )
        assert org.status_code == 201, org.text
        assert (await c.get("/api/v1/me", headers=h)).json()["organizaciones"][0]["industria"] == (
            "restaurante"
        )

        plan = await c.post(
            "/api/v1/planes",
            json={
                "nombre": "IT Plan",
                "objetivo": "LEADS",
                "presupuesto_total": 600,
                "fecha_inicio": "2026-12-01",
                "fecha_fin": "2026-12-24",
            },
            headers=h,
        )
        assert plan.status_code == 201, plan.text
        pid = plan.json()["id"]

        for tipo, monto in (("FACEBOOK", 300), ("INSTAGRAM", 200), ("WHATSAPP", 100)):
            r = await c.post(
                f"/api/v1/planes/{pid}/canales",
                json={"tipo_canal": tipo, "presupuesto_asignado": monto},
                headers=h,
            )
            assert r.status_code == 201, r.text

        r = await c.post(
            f"/api/v1/planes/{pid}/canales",
            json={"tipo_canal": "FACEBOOK", "presupuesto_asignado": 1},
            headers=h,
        )
        assert r.status_code == 409

        opt = await c.post(f"/api/v1/planes/{pid}/optimizar-presupuesto", headers=h)
        assert opt.status_code == 200, opt.text
        canales = {
            x["tipo_canal"]: x["presupuesto_asignado"] for x in opt.json()["plan"]["canales"]
        }
        assert round(sum(canales.values()), 2) == 600
        assert canales["FACEBOOK"] < 300  # bajó (se actualiza antes que los que suben)

        detalle = (await c.get(f"/api/v1/planes/{pid}", headers=h)).json()
        assert detalle["estado"] == "OPTIMIZADO"
        assert detalle["ultima_optimizacion"]["algoritmo"] == "reglas_v1"

        bajar = await c.put(
            f"/api/v1/planes/{pid}",
            json={
                "nombre": "IT Plan",
                "objetivo": "LEADS",
                "presupuesto_total": 100,
                "fecha_inicio": "2026-12-01",
                "fecha_fin": "2026-12-24",
            },
            headers=h,
        )
        assert bajar.status_code == 422

        lista = (await c.get("/api/v1/planes", headers=h)).json()
        assert lista["total"] == 1

        assert (await c.delete(f"/api/v1/planes/{pid}", headers=h)).status_code == 204
        assert (await c.get(f"/api/v1/planes/{pid}", headers=h)).status_code == 404
