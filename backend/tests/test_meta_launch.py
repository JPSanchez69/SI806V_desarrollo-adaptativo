"""Lanzamiento a Meta: endpoint (API), mapeo de parámetros y handler del worker."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.modules.meta.graph import MetaApiError, _encode
from app.modules.meta.launch import LaunchCampaignHandler
from app.modules.meta.mapping import build_adset_params, build_campaign_params, schedule
from app.modules.plans.domain import Channel, Plan
from app.shared.events import CAMPAIGN_LAUNCH_REQUESTED, DomainEvent
from tests.fakes import FakeMetaAds, FakeMetaCampaignRepository

BASE = "/api/v1/planes"


def _optimized_plan(client, auth, plan):
    for tipo in ("FACEBOOK", "INSTAGRAM"):
        client.post(
            f"{BASE}/{plan['id']}/canales",
            json={"tipo_canal": tipo, "presupuesto_asignado": 100},
            headers=auth,
        )
    assert (
        client.post(f"{BASE}/{plan['id']}/optimizar-presupuesto", headers=auth).status_code == 200
    )
    # Foto + destino: requisitos para lanzar.
    r = client.post(
        f"{BASE}/{plan['id']}/creativos/imagen",
        files={"imagen": ("pollo.jpg", b"\xff\xd8jpegdata", "image/jpeg")},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    r = client.put(
        f"{BASE}/{plan['id']}/creativos/destino",
        json={"tipo": "WEB", "url": "https://donpepe.pe"},
        headers=auth,
    )
    assert r.status_code == 200, r.text


# ---------------- API: POST /lanzar ----------------


def test_lanzar_requiere_plan_optimizado_409(client, auth, plan):
    client.post(
        f"{BASE}/{plan['id']}/canales",
        json={"tipo_canal": "FACEBOOK", "presupuesto_asignado": 100},
        headers=auth,
    )
    assert client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth).status_code == 409


def test_lanzar_sin_canales_422(client, auth, plan):
    res = client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth)
    assert res.status_code == 422
    assert res.json()["rule"] == "NO_CHANNELS"


def test_lanzar_encola_evento_202(client, auth, plan, event_repo, dispatcher):
    _optimized_plan(client, auth, plan)
    res = client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth)
    assert res.status_code == 202, res.text
    body = res.json()
    assert body["estado"] == "PENDING"
    ev = event_repo.events[UUID(body["evento_id"])]
    assert ev.type == CAMPAIGN_LAUNCH_REQUESTED
    assert ev.status == "DISPATCHED"  # el despachador aceptó → marcado
    assert dispatcher.sent[0].id == ev.id


def test_doble_lanzamiento_en_curso_409(client, auth, plan):
    _optimized_plan(client, auth, plan)
    assert client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth).status_code == 202
    assert client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth).status_code == 409


def test_meta_no_configurado_422(client, auth, plan, settings):
    _optimized_plan(client, auth, plan)
    settings.meta_ad_account_id = ""
    res = client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth)
    assert res.status_code == 422
    assert res.json()["rule"] == "META_NOT_CONFIGURED"


def test_lanzar_plan_ajeno_404(client, auth, auth_b, plan):
    client.post("/api/v1/organizaciones", json={"nombre": "B"}, headers=auth_b)
    assert client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth_b).status_code == 404


# ---------------- Mapeo a la Marketing API ----------------


def _plan(**kw) -> Plan:
    now = datetime(2026, 11, 10, tzinfo=UTC)
    p = Plan(
        id=uuid4(),
        organization_id=uuid4(),
        nombre="Navidad",
        objetivo="LEADS",
        presupuesto_total=Decimal("600"),
        moneda="PEN",
        fecha_inicio=date(2026, 12, 1),
        fecha_fin=date(2026, 12, 24),
        estado="OPTIMIZADO",
        descripcion_negocio=None,
        created_by=None,
        created_at=now,
        updated_at=now,
    )
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def _ch(plan: Plan, tipo: str, objetivo: str = "LEADS", monto: str = "200.50", bt="LIFETIME"):
    now = datetime(2026, 11, 10, tzinfo=UTC)
    return Channel(uuid4(), plan.id, tipo, objetivo, bt, Decimal(monto), None, now, now)


def test_campana_en_pausa_sin_presupuesto_compartido():
    p = _plan()
    params = build_campaign_params(p, _ch(p, "FACEBOOK"))
    assert params["status"] == "PAUSED"
    assert params["is_adset_budget_sharing_enabled"] is False
    assert params["special_ad_categories"] == []
    assert params["objective"] == "OUTCOME_TRAFFIC"  # LEADS en FB → tráfico (v1)


@pytest.mark.parametrize(
    ("tipo", "objetivo", "esperado"),
    [
        ("FACEBOOK", "ALCANCE", "OUTCOME_AWARENESS"),
        ("INSTAGRAM", "TRAFICO", "OUTCOME_TRAFFIC"),
        ("WHATSAPP", "LEADS", "OUTCOME_ENGAGEMENT"),
    ],
)
def test_objetivo_por_canal(tipo, objetivo, esperado):
    p = _plan()
    assert build_campaign_params(p, _ch(p, tipo, objetivo))["objective"] == esperado


def test_adset_presupuesto_en_centimos_y_ubicaciones():
    p = _plan()
    now = datetime(2026, 11, 10, tzinfo=UTC)
    ig = build_adset_params(p, _ch(p, "INSTAGRAM"), "c1", page_id="9", country="PE", now=now)
    assert ig["lifetime_budget"] == 20050
    assert ig["targeting"]["publisher_platforms"] == ["instagram"]
    assert ig["targeting"]["geo_locations"] == {"countries": ["PE"]}
    assert ig["optimization_goal"] == "LINK_CLICKS"
    assert "end_time" in ig and ig["status"] == "PAUSED"

    wa = build_adset_params(
        p, _ch(p, "WHATSAPP", bt="DAILY"), "c2", page_id="9", country="PE", now=now
    )
    assert wa["daily_budget"] == 20050
    assert wa["destination_type"] == "WHATSAPP"
    assert wa["promoted_object"] == {"page_id": "9"}
    assert wa["optimization_goal"] == "CONVERSATIONS"


def test_inicio_nunca_en_el_pasado():
    p = _plan(fecha_inicio=date(2026, 1, 1), fecha_fin=date(2026, 1, 2))
    now = datetime(2026, 11, 10, 12, tzinfo=UTC)
    start, end = schedule(p, now)
    assert start > now and end > start


def test_encode_form_graph():
    out = _encode({"a": [], "b": {"x": 1}, "c": False, "d": None, "e": 5})
    assert out == {"a": "[]", "b": '{"x":1}', "c": "false", "e": "5"}


# ---------------- Handler del worker ----------------


@pytest.fixture
def launch_env(plan_repo, settings):
    async def _setup():
        p = _plan()
        # El canal WHATSAPP de planes antiguos se omite al lanzar.
        p.channels = [_ch(p, "FACEBOOK"), _ch(p, "INSTAGRAM"), _ch(p, "WHATSAPP")]
        await plan_repo.add(p)
        metas, ads = FakeMetaCampaignRepository(), FakeMetaAds()
        handler = LaunchCampaignHandler(plan_repo, metas, ads, settings)
        ev = DomainEvent(p.organization_id, p.id, CAMPAIGN_LAUNCH_REQUESTED)
        return p, metas, ads, handler, ev

    return _setup


async def test_handler_crea_todo_en_pausa_y_marca_lanzado(launch_env, plan_repo):
    p, metas, ads, handler, ev = await launch_env()
    out = await handler.handle(ev)
    assert out.ok
    assert len(ads.campaigns) == 2 and len(ads.adsets) == 2  # WHATSAPP omitido
    assert {r.status for r in metas.rows.values()} == {"PAUSED"}
    assert plan_repo.plans[p.id].estado == "LANZADO"


async def test_handler_reintento_es_idempotente(launch_env, plan_repo):
    p, metas, ads, handler, ev = await launch_env()
    ads.fail_adset_once["INSTAGRAM"] = MetaApiError("Error de Meta", code=100, transient=False)
    first = await handler.handle(ev)
    assert not first.ok and not first.transient
    assert "INSTAGRAM" in first.errors[0]
    assert plan_repo.plans[p.id].estado == "OPTIMIZADO"  # no se marca LANZADO con errores

    second = await handler.handle(ev)
    assert second.ok
    assert len(ads.campaigns) == 2  # no se duplicaron campañas
    assert len(ads.adsets) == 2
    assert plan_repo.plans[p.id].estado == "LANZADO"


async def test_handler_validate_only_no_crea_adsets(launch_env, plan_repo, settings):
    settings.meta_validate_only = True
    p, metas, ads, handler, ev = await launch_env()
    out = await handler.handle(ev)
    assert out.ok
    assert ads.adsets == []
    assert plan_repo.plans[p.id].estado == "OPTIMIZADO"


def test_rutas_internas_no_se_montan_en_api(settings, ec_key):
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings.app_role = "api"
    with TestClient(create_app(settings)) as c:
        assert c.post("/internal/events", json={"event_id": str(uuid4())}).status_code == 404
        assert "/api/v1/planes/{plan_id}/lanzar" in c.get("/openapi.json").json()["paths"]
