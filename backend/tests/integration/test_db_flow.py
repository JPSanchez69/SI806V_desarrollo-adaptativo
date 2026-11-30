"""Flujo completo contra Postgres real (Supabase) con los repositorios SQL.

Se ejecuta solo con RUN_DB_TESTS=1 y DATABASE_URL configurada (backend/.env).
Todo ocurre dentro de una transacción externa que se revierte al final: no deja datos.
"""

import os
import uuid

import httpx
import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import get_session
from app.main import create_app
from app.modules.organizations.deps import get_org_repository
from app.modules.plans.router import get_plan_repository

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS") != "1" or not get_settings().database_url,
    reason="RUN_DB_TESTS=1 y DATABASE_URL requeridos",
)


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

        for tipo, monto in (("FACEBOOK", 300), ("INSTAGRAM", 200)):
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


async def test_lanzamiento_outbox_y_worker_contra_supabase(
    db_session, settings, ec_key, make_token
):
    """POST /lanzar escribe el outbox; /internal/events (worker) crea en Meta simulado."""
    from app.core.config import get_settings as real_settings
    from app.core.security import get_token_verifier
    from app.modules.meta.router import get_event_dispatcher, get_event_repository
    from app.modules.worker.router import get_meta_ads
    from tests.conftest import StaticKeyVerifier
    from tests.fakes import FakeDispatcher, FakeMetaAds

    user_id = str(uuid.uuid4())
    await db_session.execute(
        text(
            "insert into auth.users (id, aud, role, email) "
            "values (:id, 'authenticated', 'authenticated', :e)"
        ),
        {"id": user_id, "e": f"it-{user_id[:8]}@adaptads.test"},
    )
    settings.database_url = real_settings().database_url
    app = create_app(settings)  # app_role=all, Meta "configurado"
    ads, dispatcher = FakeMetaAds(), FakeDispatcher(ok=False)  # queda PENDING (sin Cloud Tasks)

    async def _session():
        yield db_session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_token_verifier] = lambda: StaticKeyVerifier(
        settings, ec_key.public_key()
    )
    app.dependency_overrides[get_event_dispatcher] = lambda: dispatcher
    app.dependency_overrides[get_meta_ads] = lambda: ads
    from app.modules.creatives.router import get_meta_images
    from tests.fakes import FakeMetaImages

    app.dependency_overrides[get_meta_images] = lambda: FakeMetaImages()
    for dep in (get_org_repository, get_plan_repository, get_event_repository):
        app.dependency_overrides.pop(dep, None)

    h = {"Authorization": f"Bearer {make_token(sub=user_id)}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        await c.post(
            "/api/v1/organizaciones", json={"nombre": "IT", "industria": "generica"}, headers=h
        )
        pid = (
            await c.post(
                "/api/v1/planes",
                json={
                    "nombre": "IT Meta",
                    "objetivo": "TRAFICO",
                    "presupuesto_total": 400,
                    "fecha_inicio": "2026-12-01",
                    "fecha_fin": "2026-12-10",
                },
                headers=h,
            )
        ).json()["id"]
        for tipo in ("FACEBOOK", "INSTAGRAM"):
            await c.post(
                f"/api/v1/planes/{pid}/canales",
                json={"tipo_canal": tipo, "presupuesto_asignado": 100},
                headers=h,
            )
        assert (
            await c.post(f"/api/v1/planes/{pid}/optimizar-presupuesto", headers=h)
        ).status_code == 200

        # Foto + destino: requisitos para lanzar (desde el PR de anuncios).
        img = await c.post(
            f"/api/v1/planes/{pid}/creativos/imagen",
            files={"imagen": ("pollo.jpg", bytes([0xFF, 0xD8]) + b"jpegdata", "image/jpeg")},
            headers=h,
        )
        assert img.status_code == 200, img.text
        dest = await c.put(
            f"/api/v1/planes/{pid}/creativos/destino",
            json={"tipo": "WEB", "url": "https://it.adaptads.test"},
            headers=h,
        )
        assert dest.status_code == 200, dest.text

        lan = await c.post(f"/api/v1/planes/{pid}/lanzar", headers=h)
        assert lan.status_code == 202, lan.text
        ev_id = lan.json()["evento_id"]
        assert (await c.post(f"/api/v1/planes/{pid}/lanzar", headers=h)).status_code == 409

        st = (await c.get(f"/api/v1/planes/{pid}/meta", headers=h)).json()
        assert st["lanzamiento"]["estado"] == "PENDING"

        w = await c.post("/internal/events", json={"event_id": ev_id})
        assert w.status_code == 200 and w.json()["status"] == "done", w.text
        assert len(ads.campaigns) == 2 and len(ads.adsets) == 2
        assert len(ads.ads) >= 2  # un anuncio nuevo por variante de texto

        st = (await c.get(f"/api/v1/planes/{pid}/meta", headers=h)).json()
        assert st["plan_estado"] == "LANZADO"
        assert st["lanzamiento"]["estado"] == "DONE"
        assert {x["estado"] for x in st["campanas"]} == {"PAUSED"}
        assert all(x["meta_adset_id"] for x in st["campanas"])

        again = await c.post("/internal/events", json={"event_id": ev_id})
        assert again.json()["status"] == "skip"  # idempotente

        assert (await c.post("/internal/cron/keepalive")).json() == {"status": "ok"}


async def test_propuesta_ia_aplicar_y_uso_contra_supabase(db_session, settings, ec_key, make_token):
    """Propuesta (LLM simulado) → tablas reales → aplicar (trigger Σ) → /uso (SQL)."""
    from app.core.config import get_settings as real_settings
    from app.core.security import get_token_verifier
    from app.modules.ai.router import get_ai_repository, get_llm
    from tests.conftest import StaticKeyVerifier
    from tests.fakes import FakeLlm
    from tests.test_ai import _guion_ok

    user_id = str(uuid.uuid4())
    await db_session.execute(
        text(
            "insert into auth.users (id, aud, role, email) "
            "values (:id, 'authenticated', 'authenticated', :e)"
        ),
        {"id": user_id, "e": f"it-{user_id[:8]}@adaptads.test"},
    )
    settings.database_url = real_settings().database_url
    app = create_app(settings)
    llm = FakeLlm(_guion_ok())

    async def _session():
        yield db_session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_token_verifier] = lambda: StaticKeyVerifier(
        settings, ec_key.public_key()
    )
    app.dependency_overrides[get_llm] = lambda: llm
    for dep in (get_org_repository, get_plan_repository, get_ai_repository):
        app.dependency_overrides.pop(dep, None)

    h = {"Authorization": f"Bearer {make_token(sub=user_id)}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        await c.post(
            "/api/v1/organizaciones",
            json={"nombre": "IT IA", "industria": "restaurante"},
            headers=h,
        )
        pid = (
            await c.post(
                "/api/v1/planes",
                json={
                    "nombre": "IT IA",
                    "objetivo": "LEADS",
                    "presupuesto_total": 600,
                    "fecha_inicio": "2026-12-01",
                    "fecha_fin": "2026-12-24",
                },
                headers=h,
            )
        ).json()["id"]
        # Canal previo grande: aplicar debe bajarlo antes de subir los demás (trigger Σ).
        await c.post(
            f"/api/v1/planes/{pid}/canales",
            json={"tipo_canal": "FACEBOOK", "presupuesto_asignado": 550},
            headers=h,
        )
        prop = await c.post(f"/api/v1/planes/{pid}/propuesta", headers=h)
        assert prop.status_code == 200, prop.text
        assert prop.json()["origen"] == "IA"

        again = await c.post(f"/api/v1/planes/{pid}/propuesta", headers=h)
        assert again.json()["id"] == prop.json()["id"]  # caché real por input_hash

        ap = await c.post(f"/api/v1/planes/{pid}/propuesta/{prop.json()['id']}/aplicar", headers=h)
        assert ap.status_code == 200, ap.text
        canales = {x["tipo_canal"]: x["presupuesto_asignado"] for x in ap.json()["canales"]}
        # WHATSAPP (propuesta antigua del guion) se descarta: IG 71,4 % y FB 28,6 % de 600.
        assert canales == {"INSTAGRAM": 428.4, "FACEBOOK": 171.6}

        uso = await c.get("/api/v1/uso", headers=h)
        assert uso.status_code == 200, uso.text
        t = uso.json()["totales"]
        assert t["solicitudes"] == 2 and t["desde_cache"] == 1
        assert t["tokens_entrada"] == 2000 and t["tokens_salida"] == 395
        assert t["latencia_p95"] is not None
        assert uso.json()["por_dia"][0]["solicitudes"] == 2
        assert {m["status"] for m in uso.json()["por_modelo"]} == {"OK", "CACHE"}


async def test_entrevista_y_perfil_contra_supabase(db_session, settings, ec_key, make_token):
    """Perfil versionado + sesión con JSONB actualizado paso a paso + diagnóstico."""
    from app.core.config import get_settings as real_settings
    from app.core.security import get_token_verifier
    from app.modules.agent.deps import get_agent_repository
    from app.modules.ai.router import get_ai_repository, get_llm
    from tests.conftest import StaticKeyVerifier
    from tests.fakes import FakeLlm
    from tests.test_agent import DIAG_IA, _json

    user_id = str(uuid.uuid4())
    await db_session.execute(
        text(
            "insert into auth.users (id, aud, role, email) "
            "values (:id, 'authenticated', 'authenticated', :e)"
        ),
        {"id": user_id, "e": f"it-{user_id[:8]}@adaptads.test"},
    )
    settings.database_url = real_settings().database_url
    app = create_app(settings)
    llm = FakeLlm(
        [
            _json({"descripcion": "Pollería", "ubicacion": {"distrito": "Los Olivos"}}),
            _json(DIAG_IA),
        ]
    )

    async def _session():
        yield db_session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_token_verifier] = lambda: StaticKeyVerifier(
        settings, ec_key.public_key()
    )
    app.dependency_overrides[get_llm] = lambda: llm
    for dep in (get_org_repository, get_plan_repository, get_ai_repository, get_agent_repository):
        app.dependency_overrides.pop(dep, None)

    h = {"Authorization": f"Bearer {make_token(sub=user_id)}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        await c.post("/api/v1/organizaciones", json={"nombre": "IT Agente"}, headers=h)
        s = (
            await c.post(
                "/api/v1/agente/sesiones", json={"mensaje": "quiero ser conocido"}, headers=h
            )
        ).json()
        assert s["pregunta"]["id"] == "atiende"
        r = await c.post(
            f"/api/v1/agente/sesiones/{s['id']}/respuestas",
            json={"pregunta_id": "atiende", "valor": "LOCAL"},
            headers=h,
        )
        assert r.status_code == 200, r.text
        s2 = (await c.get(f"/api/v1/agente/sesiones/{s['id']}", headers=h)).json()
        assert s2["preguntas_hechas"] == 1  # JSONB persistido entre requests
        assert len(s2["mensajes"]) == len(r.json()["mensajes"])

        fin = (await c.post(f"/api/v1/agente/sesiones/{s['id']}/finalizar", headers=h)).json()
        assert fin["estado"] == "DIAGNOSTICADO" and fin["diagnostico"]["origen"] == "IA"

        perfil = (await c.get("/api/v1/perfil-negocio", headers=h)).json()
        assert perfil["perfil"]["ubicacion"]["atiende"] == "LOCAL"
        assert perfil["version"] >= 2  # versionado
        uso = (await c.get("/api/v1/uso", headers=h)).json()
        assert uso["totales"]["solicitudes"] == 2  # extracción + diagnóstico
