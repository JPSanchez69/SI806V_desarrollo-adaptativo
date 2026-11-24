"""Imágenes generadas con IA: autocrítica, topes, desactivación y uso como foto."""

import pytest

from app.modules.ai.repository import AiUsage
from app.modules.creatives.ai_images import construir_prompt, generar_con_autocritica
from app.modules.creatives.service import FEATURE_IMAGEN
from tests.fakes import FakeImageGen

BASE = "/api/v1/planes"


def _plan(client, auth):
    r = client.post(
        BASE,
        json={
            "nombre": "interno",
            "objetivo": "LEADS",
            "presupuesto_total": 600,
            "fecha_inicio": "2026-12-01",
            "fecha_fin": "2026-12-24",
            "descripcion_negocio": "Carteras personalizadas con billetera a juego",
        },
        headers=auth,
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def ia_on(settings):
    settings.ai_images_enabled = True
    return settings


def test_prompt_prohibe_texto_y_usa_la_intencion():
    p = construir_prompt(
        {"oferta": "tortas", "objetivo": "LEADS", "rubro": "panaderia", "ciudad": "Lima"},
        ["tiene texto"],
    )
    assert "tortas" in p and "Lima" in p and "PROHIBIDO" in p
    assert "Corrige estos problemas" in p and "tiene texto" in p


async def test_autocritica_regenera_si_el_puntaje_es_bajo(settings):
    gen = FakeImageGen(puntajes=[5, 8])
    img = await generar_con_autocritica(gen, settings, {"oferta": "carteras", "objetivo": "LEADS"})
    assert img.intentos == 2 and img.puntaje == 8
    assert "tiene texto visible" in gen.prompts[1]  # el 2.º intento corrige lo que vio el crítico
    assert img.costo_usd > 2 * settings.ai_image_price_usd - 1e-9


async def test_autocritica_se_queda_con_la_mejor_si_ninguna_aprueba(settings):
    img = await generar_con_autocritica(
        FakeImageGen(puntajes=[6, 4]), settings, {"oferta": "x", "objetivo": "LEADS"}
    )
    assert img.puntaje == 6 and img.intentos == 2


def test_desactivado_pide_una_foto(client, auth, org):
    p = _plan(client, auth)
    r = client.post(f"{BASE}/{p['id']}/creativos/generar", headers=auth)
    assert r.status_code == 503
    assert client.get(f"{BASE}/{p['id']}/creativos", headers=auth).json()["ia_disponible"] is False


def test_genera_candidata_publica_en_r2_y_registra_costo(
    client, auth, org, ia_on, publisher, ai_repo
):
    p = _plan(client, auth)
    r = client.post(f"{BASE}/{p['id']}/creativos/generar", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ia_disponible"] is True
    cand = body["ia_candidatas"][0]
    assert cand["url"].startswith("https://adaptads-landings.adaptads.workers.dev/img/")
    assert cand["puntaje"] == 8 and "mime" not in cand
    assert any(k.startswith("img/") for k in publisher.objects)
    uso = [u for u in ai_repo.usage if u.feature == FEATURE_IMAGEN]
    assert uso and uso[0].cost_usd > 0 and uso[0].status == "OK"


def test_tope_por_plan(client, auth, org, ia_on):
    ia_on.ai_images_per_plan = 1
    p = _plan(client, auth)
    assert client.post(f"{BASE}/{p['id']}/creativos/generar", headers=auth).status_code == 200
    r = client.post(f"{BASE}/{p['id']}/creativos/generar", headers=auth)
    assert r.status_code == 422 and r.json()["rule"] == "AI_IMAGE_LIMIT"


async def test_tope_global_de_gasto(client, auth, org, ia_on, ai_repo):
    p = _plan(client, auth)
    await ai_repo.add_usage(
        AiUsage(
            organization_id=org["id"],
            feature=FEATURE_IMAGEN,
            model="x",
            status="OK",
            cost_usd=ia_on.ai_images_budget_usd,
        )
    )
    r = client.post(f"{BASE}/{p['id']}/creativos/generar", headers=auth)
    assert r.status_code == 422 and r.json()["rule"] == "AI_IMAGE_BUDGET"


def test_fallo_de_vertex_502_y_queda_registrado(client, auth, org, ia_on, image_gen, ai_repo):
    image_gen.fail = True
    p = _plan(client, auth)
    r = client.post(f"{BASE}/{p['id']}/creativos/generar", headers=auth)
    assert r.status_code == 502
    assert ai_repo.usage[-1].status == "ERROR"


def test_usar_candidata_la_sube_a_meta(client, auth, org, ia_on, monkeypatch):
    import httpx

    p = _plan(client, auth)
    cand = client.post(f"{BASE}/{p['id']}/creativos/generar", headers=auth).json()["ia_candidatas"][
        0
    ]

    class _Resp:
        content = bytes([0xFF, 0xD8]) + b"jpeg"

        def raise_for_status(self):
            return None

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            assert url == cand["url"]
            return _Resp()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    r = client.post(f"{BASE}/{p['id']}/creativos/ia/{cand['id']}/usar", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["tiene_imagen"] is True
