"""Ciclo adaptativo: bandit, fatiga, predicción, sincronización real y campaña demo."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from app.modules.adaptive.engine import (
    ChannelState,
    InsightRow,
    ciclo,
    detectar_fatiga,
    predecir,
)
from app.modules.adaptive.service import AdaptiveService, parse_insight
from app.modules.meta.repository import MetaCampaign
from tests.fakes import FakeMetaAds

BASE = "/api/v1/planes"
HOY = date(2026, 12, 10)


def _rows(tipo, variante, dias, imp, gasto, res, clics=None, hasta=HOY):
    return [
        InsightRow(
            tipo_canal=tipo,
            variante=variante,
            fecha=hasta - timedelta(days=i),
            impresiones=imp,
            clics=clics if clics is not None else imp // 80,
            gasto=Decimal(gasto),
            resultados=res,
        )
        for i in range(dias)
    ]


def _canales():
    return [
        ChannelState("FACEBOOK", Decimal("300"), {1, 2}),
        ChannelState("INSTAGRAM", Decimal("300"), {1, 2}),
    ]


# ---------------- Núcleo puro ----------------


def test_redistribuye_hacia_el_mejor_canal_y_cuadra_el_total():
    rows = (
        _rows("FACEBOOK", 1, 6, 1500, "15", 9)
        + _rows("FACEBOOK", 2, 6, 1500, "15", 8)
        + _rows("INSTAGRAM", 1, 6, 1500, "15", 2)
        + _rows("INSTAGRAM", 2, 6, 1500, "15", 1)
    )
    res = ciclo(
        canales=_canales(),
        rows=rows,
        total=Decimal("600"),
        moneda="PEN",
        hoy=HOY,
        fecha_fin=date(2026, 12, 24),
    )
    assert res.nuevos_totales is not None
    gastado = Decimal("180")  # 6 días × 30 por canal
    restante_fb = res.nuevos_totales["FACEBOOK"] - gastado
    restante_ig = res.nuevos_totales["INSTAGRAM"] - gastado
    assert restante_fb > restante_ig
    assert sum(res.nuevos_totales.values()) == Decimal("600")  # Σ == total exacto
    assert restante_ig >= Decimal("5") * 14  # mínimo diario de Meta × días restantes
    tipos = [d.tipo for d in res.decisiones]
    assert "REDISTRIBUIR" in tipos and "PREDICCION" in tipos


def test_sin_datos_suficientes_mantiene():
    rows = _rows("FACEBOOK", 1, 1, 200, "2", 1) + _rows("INSTAGRAM", 1, 1, 200, "2", 0)
    res = ciclo(
        canales=_canales(),
        rows=rows,
        total=Decimal("600"),
        moneda="PEN",
        hoy=HOY,
        fecha_fin=date(2026, 12, 24),
    )
    assert res.nuevos_totales is None
    assert res.decisiones[0].tipo == "MANTENER"


def test_pausa_variante_peor_pero_nunca_la_ultima():
    rows = (
        _rows("FACEBOOK", 1, 6, 2000, "18", 12)
        + _rows("FACEBOOK", 2, 6, 2000, "18", 1)
        + _rows("INSTAGRAM", 1, 6, 2000, "18", 1)
    )
    canales = [
        ChannelState("FACEBOOK", Decimal("300"), {1, 2}),
        ChannelState("INSTAGRAM", Decimal("300"), {1}),  # una sola variante: intocable
    ]
    res = ciclo(
        canales=canales,
        rows=rows,
        total=Decimal("600"),
        moneda="PEN",
        hoy=HOY,
        fecha_fin=date(2026, 12, 24),
    )
    assert res.pausar == [("FACEBOOK", 2)]
    assert canales[0].variantes_activas == {1}


def test_detecta_fatiga_por_caida_de_ctr():
    previos = _rows("INSTAGRAM", 1, 3, 1000, "10", 3, clics=20, hasta=HOY - timedelta(days=3))
    recientes = _rows("INSTAGRAM", 1, 3, 1000, "10", 3, clics=10, hasta=HOY)
    assert detectar_fatiga(previos + recientes, HOY) is True
    estable = _rows("INSTAGRAM", 1, 6, 1000, "10", 3, clics=20)
    assert detectar_fatiga(estable, HOY) is False


def test_prediccion_con_rango_y_es_reproducible():
    import random

    rows = _rows("FACEBOOK", 1, 7, 1000, "10", 5)
    a = predecir(rows, Decimal("100"), random.Random(1))  # noqa: S311
    b = predecir(rows, Decimal("100"), random.Random(1))  # noqa: S311
    assert a == b
    assert a["resultados_acumulados"] == 35
    assert a["resultados_esperados"] == 85  # 35 + 0.5 por sol × 100
    assert a["rango"][0] <= a["resultados_esperados"] <= a["rango"][1]


def test_parse_insight_usa_la_accion_del_objetivo():
    raw = {
        "date_start": "2026-12-05",
        "impressions": "1200",
        "reach": "900",
        "clicks": "30",
        "spend": "12.34",
        "actions": [
            {"action_type": "link_click", "value": "25"},
            {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "4"},
        ],
    }
    r = parse_insight(raw, "LEADS", "FACEBOOK", 1)
    assert (r.resultados, r.clics, r.gasto) == (4, 30, Decimal("12.34"))
    assert parse_insight(raw, "TRAFICO", "FACEBOOK", 1).resultados == 25


# ---------------- Campaña demo (simulada) ----------------


def test_demo_crea_una_sola_campana_simulada(client, auth, org, adaptive_repo):
    r = client.post(f"{BASE}/demo", headers=auth)
    assert r.status_code == 201, r.text
    demo = r.json()
    assert demo["es_demo"] is True
    assert round(sum(float(c["presupuesto_asignado"]) for c in demo["canales"]), 2) == 900
    # Segunda vez: la misma demo.
    r2 = client.post(f"{BASE}/demo", headers=auth)
    assert r2.status_code == 200 and r2.json()["id"] == demo["id"]

    decs = client.get(f"{BASE}/{demo['id']}/decisiones", headers=auth).json()
    tipos = {d["tipo"] for d in decs}
    assert {"REDISTRIBUIR", "PAUSAR_VARIANTE", "PREDICCION", "APRENDIZAJE"} <= tipos
    assert all(d["simulada"] for d in decs)

    res = client.get(f"{BASE}/{demo['id']}/resultados", headers=auth).json()
    assert res["simulado"] is True
    assert len(res["dias"]) == 14 and res["prediccion"]
    # Todo quedó como SIMULADA; nada como REAL.
    assert {k[4] for k in adaptive_repo.insights} == {"SIMULADA"}


def test_demo_no_se_lanza_ni_se_activa(client, auth, org):
    demo = client.post(f"{BASE}/demo", headers=auth).json()
    assert client.post(f"{BASE}/{demo['id']}/lanzar", headers=auth).status_code == 409
    r = client.post(f"{BASE}/{demo['id']}/activar", json={"confirmar_monto": 1}, headers=auth)
    assert r.status_code == 409


async def test_sync_ignora_la_demo_sin_llamar_a_meta(
    client, auth, org, plan_repo, meta_repo, adaptive_repo
):
    demo = client.post(f"{BASE}/demo", headers=auth).json()
    ads = FakeMetaAds()
    svc = AdaptiveService(plan_repo, meta_repo, adaptive_repo, ads, hoy=HOY)
    out = await svc.sync_plan(UUID(org["id"]), UUID(demo["id"]))
    assert out == [] and not getattr(ads, "insights_by_ad", None)


# ---------------- Campañas reales: sincronizar, decidir y aplicar ----------------


async def _plan_activo(client, auth, plan, plan_repo, meta_repo):
    for tipo in ("FACEBOOK", "INSTAGRAM"):
        r = client.post(
            f"{BASE}/{plan['id']}/canales",
            json={"tipo_canal": tipo, "presupuesto_asignado": 300},
            headers=auth,
        )
        assert r.status_code == 201, r.text
    pid = UUID(plan["id"])
    p = plan_repo.plans[pid]
    p.estado = "ACTIVO"
    for i, ch in enumerate(p.channels, start=1):
        await meta_repo.save(
            MetaCampaign(
                plan_id=pid,
                channel_id=ch.id,
                meta_campaign_id=f"camp_{i}",
                meta_adset_id=f"adset_{i}",
                meta_ads=[
                    {"variante": 1, "creative_id": "c", "ad_id": f"ad_{i}1"},
                    {"variante": 2, "creative_id": "c", "ad_id": f"ad_{i}2"},
                ],
                status="ACTIVE",
            )
        )
    return p


def _raw(dias, imp, gasto, leads):
    return [
        {
            "date_start": (HOY - timedelta(days=i)).isoformat(),
            "impressions": str(imp),
            "reach": str(imp // 2),
            "clicks": str(imp // 80),
            "spend": gasto,
            "actions": [{"action_type": "lead", "value": str(leads)}],
        }
        for i in range(dias)
    ]


async def test_sync_real_redistribuye_y_aplica_en_meta(
    client, auth, plan, plan_repo, meta_repo, adaptive_repo
):
    p = await _plan_activo(client, auth, plan, plan_repo, meta_repo)
    ads = FakeMetaAds()
    ads.insights_by_ad = {
        "ad_11": _raw(6, 1500, "15", 9),
        "ad_12": _raw(6, 1500, "15", 8),
        "ad_21": _raw(6, 1500, "15", 2),
        "ad_22": _raw(6, 1500, "15", 1),
    }
    svc = AdaptiveService(plan_repo, meta_repo, adaptive_repo, ads, hoy=HOY)
    out = await svc.sync_plan(p.organization_id, p.id)
    assert any(d.tipo == "REDISTRIBUIR" and d.aplicada for d in out)
    assert {k[4] for k in adaptive_repo.insights} == {"REAL"}
    # Presupuestos aplicados en Meta y en el plan; Σ sigue igual al total.
    assert set(ads.budgets) == {"adset_1", "adset_2"}
    canales = plan_repo.plans[p.id].channels
    fb = next(c for c in canales if c.tipo_canal == "FACEBOOK")
    assert fb.presupuesto_asignado > Decimal("300")
    assert sum(c.presupuesto_asignado for c in canales) == Decimal("600")
    assert ads.budgets["adset_1"]["lifetime"] == int(fb.presupuesto_asignado * 100)
    # El ciclo corre una vez al día: otra pasada hoy solo actualiza métricas.
    assert await svc.sync_plan(p.organization_id, p.id) == []


async def test_plan_terminado_guarda_aprendizaje_en_la_memoria(
    client, auth, plan, plan_repo, meta_repo, adaptive_repo, agent_repo
):
    p = await _plan_activo(client, auth, plan, plan_repo, meta_repo)
    ads = FakeMetaAds()
    ads.insights_by_ad = {"ad_11": _raw(5, 1500, "15", 9), "ad_21": _raw(5, 1500, "15", 1)}
    despues = p.fecha_fin + timedelta(days=1)
    svc = AdaptiveService(plan_repo, meta_repo, adaptive_repo, ads, agent_repo, hoy=despues)
    out = await svc.sync_plan(p.organization_id, p.id)
    assert [d.tipo for d in out] == ["APRENDIZAJE"]
    assert plan_repo.plans[p.id].estado == "FINALIZADO"
    stored = await agent_repo.get_profile(p.organization_id)
    hist = stored.profile.historial_resultados
    assert hist and hist[0]["mejor_canal"] == "FACEBOOK"
    assert "Resultado de la campaña" in stored.profile.resumen()
