"""Activar / pausar: confirmación del gasto, outbox y handler del worker (idempotente)."""

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from app.modules.meta.graph import MetaApiError
from app.modules.meta.repository import MetaCampaign
from app.modules.meta.status import CampaignStatusHandler, gasto_maximo_canal
from app.shared.events import CAMPAIGN_STATUS_REQUESTED
from tests.fakes import FakeMetaAds

BASE = "/api/v1/planes"


async def _lanzado(client, auth, plan, plan_repo, meta_repo, estado="LANZADO"):
    """Plan con 2 canales ya creados en Meta (campaña + conjunto + 2 anuncios cada uno)."""
    for tipo in ("FACEBOOK", "INSTAGRAM"):
        r = client.post(
            f"{BASE}/{plan['id']}/canales",
            json={"tipo_canal": tipo, "presupuesto_asignado": 100},
            headers=auth,
        )
        assert r.status_code == 201, r.text
    pid = UUID(plan["id"])
    p = plan_repo.plans[pid]
    p.estado = estado
    for i, ch in enumerate(p.channels, start=1):
        await meta_repo.save(
            MetaCampaign(
                plan_id=pid,
                channel_id=ch.id,
                meta_campaign_id=f"camp_{i}",
                meta_adset_id=f"adset_{i}",
                meta_ads=[
                    {"variante": 1, "creative_id": f"cr_{i}1", "ad_id": f"ad_{i}1"},
                    {"variante": 2, "creative_id": f"cr_{i}2", "ad_id": f"ad_{i}2"},
                ],
                status="PAUSED",
            )
        )
    return p


def _resumen(client, auth, plan):
    r = client.get(f"{BASE}/{plan['id']}/activacion", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------- API ----------------


async def test_resumen_muestra_gasto_maximo(client, auth, plan, plan_repo, meta_repo):
    p = await _lanzado(client, auth, plan, plan_repo, meta_repo)
    body = _resumen(client, auth, plan)
    esperado = sum(gasto_maximo_canal(p, c) for c in p.channels)
    assert Decimal(body["gasto_maximo"]) == esperado
    assert len(body["canales"]) == 2
    assert body["moneda"] == "PEN"


async def test_activar_sin_confirmar_monto_correcto_422(client, auth, plan, plan_repo, meta_repo):
    await _lanzado(client, auth, plan, plan_repo, meta_repo)
    r = client.post(f"{BASE}/{plan['id']}/activar", json={"confirmar_monto": 1}, headers=auth)
    assert r.status_code == 422
    assert r.json()["rule"] == "SPEND_NOT_CONFIRMED"


async def test_activar_con_monto_confirmado_encola_202(
    client, auth, plan, plan_repo, meta_repo, event_repo
):
    await _lanzado(client, auth, plan, plan_repo, meta_repo)
    monto = _resumen(client, auth, plan)["gasto_maximo"]
    r = client.post(f"{BASE}/{plan['id']}/activar", json={"confirmar_monto": monto}, headers=auth)
    assert r.status_code == 202, r.text
    ev = event_repo.events[UUID(r.json()["evento_id"])]
    assert ev.type == CAMPAIGN_STATUS_REQUESTED
    assert ev.payload["accion"] == "ACTIVAR"
    assert len(ev.payload["spend_caps"]) == 2
    # Un segundo cambio mientras el primero está en vuelo → 409.
    r2 = client.post(f"{BASE}/{plan['id']}/pausar", headers=auth)
    assert r2.status_code in (409,)


async def test_activar_plan_no_lanzado_409(client, auth, plan, plan_repo, meta_repo):
    await _lanzado(client, auth, plan, plan_repo, meta_repo, estado="OPTIMIZADO")
    r = client.post(f"{BASE}/{plan['id']}/activar", json={"confirmar_monto": 10}, headers=auth)
    assert r.status_code == 409


async def test_pausar_solo_si_activo_409(client, auth, plan, plan_repo, meta_repo):
    await _lanzado(client, auth, plan, plan_repo, meta_repo)
    assert client.post(f"{BASE}/{plan['id']}/pausar", headers=auth).status_code == 409


def test_activar_sin_anuncios_en_meta_422(client, auth, plan):
    client.post(
        f"{BASE}/{plan['id']}/canales",
        json={"tipo_canal": "FACEBOOK", "presupuesto_asignado": 100},
        headers=auth,
    )
    r = client.post(f"{BASE}/{plan['id']}/activar", json={"confirmar_monto": 10}, headers=auth)
    assert r.status_code == 422
    assert r.json()["rule"] == "NOTHING_TO_ACTIVATE"


def test_activar_plan_ajeno_404(client, auth_b, plan):
    r = client.post(f"{BASE}/{plan['id']}/activar", json={"confirmar_monto": 10}, headers=auth_b)
    assert r.status_code in (403, 404)


# ---------------- Gasto máximo ----------------


def test_gasto_maximo_diario_por_dias_restantes():
    from app.modules.plans.domain import Channel, Plan  # noqa: F401 — solo tipos

    class P:  # mínimo necesario
        fecha_inicio, fecha_fin = date(2026, 12, 1), date(2026, 12, 10)

    class C:
        budget_type, presupuesto_asignado = "DAILY", Decimal("5")

    assert gasto_maximo_canal(P, C, hoy=date(2026, 11, 20)) == Decimal("50.00")  # 10 días
    assert gasto_maximo_canal(P, C, hoy=date(2026, 12, 8)) == Decimal("15.00")  # quedan 3
    C.budget_type = "LIFETIME"
    assert gasto_maximo_canal(P, C, hoy=date(2026, 12, 8)) == Decimal("5.00")


# ---------------- Worker ----------------


@pytest.fixture
def status_env(client, auth, plan, plan_repo, meta_repo, event_repo):
    async def _make(accion: str, estado: str):
        await _lanzado(client, auth, plan, plan_repo, meta_repo, estado=estado)
        if accion == "ACTIVAR":
            monto = _resumen(client, auth, plan)["gasto_maximo"]
            r = client.post(
                f"{BASE}/{plan['id']}/activar", json={"confirmar_monto": monto}, headers=auth
            )
        else:
            r = client.post(f"{BASE}/{plan['id']}/pausar", headers=auth)
        assert r.status_code == 202, r.text
        ev = event_repo.events[UUID(r.json()["evento_id"])]
        ads = FakeMetaAds()
        return ev, ads, CampaignStatusHandler(plan_repo, meta_repo, ads)

    return _make


async def test_activar_pone_tope_y_activa_campana_al_final(status_env, plan_repo, meta_repo):
    ev, ads, handler = await status_env("ACTIVAR", "LANZADO")
    out = await handler.handle(ev)
    assert out.ok, out.errors
    assert set(ads.caps) == {"camp_1", "camp_2"}
    objs = [o for o, s in ads.status_calls if s == "ACTIVE"]
    # anuncios → conjunto → campaña
    assert objs[:4] == ["ad_11", "ad_12", "adset_1", "camp_1"]
    assert plan_repo.plans[ev.aggregate_id].estado == "ACTIVO"
    assert {r.status for r in meta_repo.rows.values()} == {"ACTIVE"}


async def test_pausar_corta_la_campana_primero(status_env, plan_repo):
    ev, ads, handler = await status_env("PAUSAR", "ACTIVO")
    out = await handler.handle(ev)
    assert out.ok
    assert ads.status_calls[0] == ("camp_1", "PAUSED")
    assert not getattr(ads, "caps", {})  # pausar no toca el tope
    assert plan_repo.plans[ev.aggregate_id].estado == "PAUSADO"


async def test_tope_rechazado_por_meta_no_bloquea(status_env, plan_repo):
    ev, ads, handler = await status_env("ACTIVAR", "PAUSADO")
    ads.fail_cap = MetaApiError("spend_cap mínimo", code=100)
    out = await handler.handle(ev)
    assert out.ok and out.warnings
    assert plan_repo.plans[ev.aggregate_id].estado == "ACTIVO"


async def test_error_transitorio_reintenta_e_idempotente(status_env, plan_repo):
    ev, ads, handler = await status_env("ACTIVAR", "LANZADO")
    ads.fail_status = MetaApiError("timeout", code=2, transient=True)
    out = await handler.handle(ev)
    assert not out.ok and out.transient
    assert plan_repo.plans[ev.aggregate_id].estado == "LANZADO"  # no cambia a medias
    out2 = await handler.handle(ev)  # reintento: deja todo activo
    assert out2.ok
    assert plan_repo.plans[ev.aggregate_id].estado == "ACTIVO"
