"""Estructura de la campaña para revisar: antes (vista previa) y después de lanzar (Meta)."""

from uuid import UUID

from app.modules.meta.repository import MetaCampaign
from tests.test_ai import _guion_ok

BASE = "/api/v1/planes"


def _plan_con_propuesta(client, auth, plan, llm):
    client.post(
        f"{BASE}/{plan['id']}/canales",
        json={"tipo_canal": "FACEBOOK", "presupuesto_asignado": 500},
        headers=auth,
    )
    llm.script = _guion_ok()
    prop = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth).json()
    r = client.post(f"{BASE}/{plan['id']}/propuesta/{prop['id']}/aplicar", headers=auth)
    assert r.status_code == 200, r.text


def test_vista_previa_antes_de_lanzar(client, auth, plan, llm):
    _plan_con_propuesta(client, auth, plan, llm)
    r = client.get(f"{BASE}/{plan['id']}/estructura", headers=auth)
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["lanzado"] is False and e["ads_manager_url"] is None
    assert "Falta la foto de los anuncios." in e["avisos"]
    tipos = {c["tipo_canal"] for c in e["campanas"]}
    assert tipos == {"INSTAGRAM", "FACEBOOK"}
    ig = next(c for c in e["campanas"] if c["tipo_canal"] == "INSTAGRAM")
    assert ig["estado"] == "BORRADOR" and ig["meta_id"] is None
    assert ig["objetivo_texto"]
    cj = ig["conjunto"]
    assert cj["presupuesto"]["tipo"] == "TOTAL" and float(cj["presupuesto"]["monto"]) > 0
    assert cj["audiencia"]["edad_min"] == 20 and cj["audiencia"]["edad_max"] == 50
    assert cj["audiencia"]["ubicaciones"] == ["Los Olivos, Lima"]
    assert "Instagram · Stories" in cj["ubicaciones_anuncio"]
    assert cj["optimizacion_texto"]
    assert ig["anuncios"] and ig["anuncios"][0]["texto"]
    assert ig["anuncios"][0]["cta_texto"]


async def test_despues_de_lanzar_muestra_ids_estado_real_y_ads_manager(
    client, auth, plan, llm, plan_repo, meta_repo, meta_reader
):
    _plan_con_propuesta(client, auth, plan, llm)
    p = plan_repo.plans[UUID(plan["id"])]
    ig = next(c for c in p.channels if c.tipo_canal == "INSTAGRAM")
    await meta_repo.save(
        MetaCampaign(
            plan_id=p.id,
            channel_id=ig.id,
            meta_campaign_id="111",
            meta_adset_id="222",
            meta_ads=[{"variante": 1, "creative_id": "c", "ad_id": "333"}],
            status="PAUSED",
        )
    )
    meta_reader.estados = {"111": "PAUSED", "222": "PAUSED", "333": "PENDING_REVIEW"}
    e = client.get(f"{BASE}/{plan['id']}/estructura", headers=auth).json()
    assert e["lanzado"] is True
    assert "selected_campaign_ids=111" in e["ads_manager_url"]
    c = next(x for x in e["campanas"] if x["tipo_canal"] == "INSTAGRAM")
    assert (c["meta_id"], c["conjunto"]["meta_id"]) == ("111", "222")
    assert c["anuncios"][0]["meta_id"] == "333"
    assert c["anuncios"][0]["estado"] == "PENDING_REVIEW"  # leído de Meta
    assert sorted(meta_reader.consultas[0]) == ["111", "222", "333"]  # una sola consulta


async def test_si_meta_no_responde_usa_el_estado_guardado(
    client, auth, plan, llm, plan_repo, meta_repo, meta_reader
):
    _plan_con_propuesta(client, auth, plan, llm)
    p = plan_repo.plans[UUID(plan["id"])]
    await meta_repo.save(
        MetaCampaign(
            plan_id=p.id,
            channel_id=p.channels[0].id,
            meta_campaign_id="111",
            meta_adset_id="222",
            status="PAUSED",
        )
    )
    meta_reader.fail = True
    r = client.get(f"{BASE}/{plan['id']}/estructura", headers=auth)
    assert r.status_code == 200
    assert any(c["estado"] == "PAUSED" for c in r.json()["campanas"])


def test_estructura_de_plan_ajeno_404(client, auth_b, plan):
    assert client.get(f"{BASE}/{plan['id']}/estructura", headers=auth_b).status_code in (403, 404)
