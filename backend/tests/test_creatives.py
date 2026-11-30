"""Creativos (foto + destino + vista previa) y creación de anuncios en el worker."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.creatives.service import anuncios_desde_propuesta, whatsapp_link
from app.modules.meta.launch import LaunchCampaignHandler
from app.modules.meta.mapping import build_creative_params, cta_spec
from app.modules.plans.domain import Channel, Plan
from app.shared.events import CAMPAIGN_LAUNCH_REQUESTED, DomainEvent
from tests.fakes import FakeMetaAds, FakeMetaCampaignRepository

BASE = "/api/v1/planes"
JPG = ("pollo.jpg", b"\xff\xd8jpegdata", "image/jpeg")
NOW = datetime(2026, 11, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("numero", "esperado"),
    [
        ("987654321", "https://wa.me/51987654321"),
        ("+51 987 654 321", "https://wa.me/51987654321"),
        ("", None),
        (None, None),
    ],
)
def test_whatsapp_link(numero, esperado):
    assert whatsapp_link(numero) == esperado


def test_anuncios_por_variante_y_canal_sin_propuesta():
    out = {
        "canales": [
            {"tipo_canal": "INSTAGRAM", "textos": ["a", "b"], "titular": "T", "cta": "LEARN_MORE"},
        ]
    }
    ads = anuncios_desde_propuesta(out, ["INSTAGRAM", "WHATSAPP"])
    assert [(a.tipo_canal, a.variante) for a in ads] == [
        ("INSTAGRAM", 1),
        ("INSTAGRAM", 2),
        ("WHATSAPP", 1),
    ]
    assert ads[-1].cta == "WHATSAPP_MESSAGE"  # canal sin texto propuesto → genérico


def test_cta_whatsapp_abre_chat():
    assert cta_spec("WHATSAPP_MESSAGE", "https://wa.me/51")["value"] == {
        "app_destination": "WHATSAPP"
    }
    assert cta_spec("LEARN_MORE", "https://x.pe")["value"] == {"link": "https://x.pe"}


# ---------------- API ----------------


def test_subir_foto_y_vista_previa(client, auth, plan, meta_images):
    client.post(
        f"{BASE}/{plan['id']}/canales",
        json={"tipo_canal": "INSTAGRAM", "presupuesto_asignado": 100},
        headers=auth,
    )
    prev = client.get(f"{BASE}/{plan['id']}/creativos", headers=auth).json()
    assert prev["listo"] is False and "Sube una foto" in prev["faltan"][0]

    r = client.post(f"{BASE}/{plan['id']}/creativos/imagen", files={"imagen": JPG}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["tiene_imagen"] is True
    assert meta_images.uploads == [("pollo.jpg", len(JPG[1]))]

    r = client.put(
        f"{BASE}/{plan['id']}/creativos/destino",
        json={"tipo": "WEB", "url": "https://donpepe.pe"},
        headers=auth,
    )
    prev = r.json()
    assert prev["listo"] is True
    assert prev["destino_url"] == "https://donpepe.pe"
    assert prev["anuncios"][0]["tipo_canal"] == "INSTAGRAM"


def test_imagen_invalida_400(client, auth, plan):
    r = client.post(
        f"{BASE}/{plan['id']}/creativos/imagen",
        files={"imagen": ("doc.pdf", b"%PDF", "application/pdf")},
        headers=auth,
    )
    assert r.status_code == 400


def test_destino_whatsapp_requiere_numero(client, auth, plan, org):
    r = client.put(
        f"{BASE}/{plan['id']}/creativos/destino", json={"tipo": "WHATSAPP"}, headers=auth
    )
    assert r.status_code == 422 and r.json()["rule"] == "NO_WHATSAPP"
    client.put(
        f"/api/v1/organizaciones/{org['id']}",
        json={"nombre": org["nombre"], "industria": "restaurante", "whatsapp": "987654321"},
        headers=auth,
    )
    r = client.put(
        f"{BASE}/{plan['id']}/creativos/destino", json={"tipo": "WHATSAPP"}, headers=auth
    )
    assert r.json()["destino_url"] == "https://wa.me/51987654321"


def test_lanzar_sin_foto_422(client, auth, plan):
    client.post(
        f"{BASE}/{plan['id']}/canales",
        json={"tipo_canal": "FACEBOOK", "presupuesto_asignado": 100},
        headers=auth,
    )
    client.post(f"{BASE}/{plan['id']}/optimizar-presupuesto", headers=auth)
    r = client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth)
    assert r.status_code == 422 and r.json()["rule"] == "NO_CREATIVE"


def test_evento_lleva_foto_destino_y_anuncios(client, auth, plan, event_repo):
    client.post(
        f"{BASE}/{plan['id']}/canales",
        json={"tipo_canal": "FACEBOOK", "presupuesto_asignado": 100},
        headers=auth,
    )
    client.post(f"{BASE}/{plan['id']}/optimizar-presupuesto", headers=auth)
    client.post(f"{BASE}/{plan['id']}/creativos/imagen", files={"imagen": JPG}, headers=auth)
    client.put(
        f"{BASE}/{plan['id']}/creativos/destino",
        json={"tipo": "WEB", "url": "https://donpepe.pe"},
        headers=auth,
    )
    r = client.post(f"{BASE}/{plan['id']}/lanzar", headers=auth)
    assert r.status_code == 202, r.text
    payload = next(iter(event_repo.events.values())).payload
    assert payload["creativo"] == {"image_hash": "hash1", "link": "https://donpepe.pe"}
    assert payload["anuncios"][0]["tipo_canal"] == "FACEBOOK"


# ---------------- Worker: creativos y anuncios ----------------


def _plan_dom() -> Plan:
    return Plan(
        uuid4(),
        uuid4(),
        "Navidad",
        "LEADS",
        Decimal("600"),
        "PEN",
        date(2026, 12, 1),
        date(2026, 12, 24),
        "OPTIMIZADO",
        None,
        None,
        NOW,
        NOW,
    )


def test_creativo_con_imagen_texto_titular_y_cta():
    p = _plan_dom()
    ch = Channel(uuid4(), p.id, "WHATSAPP", "LEADS", "LIFETIME", Decimal("300"), None, NOW, NOW)
    params = build_creative_params(
        p,
        ch,
        {"variante": 2, "texto": "Pide aquí", "titular": "Delivery", "cta": "WHATSAPP_MESSAGE"},
        page_id="9",
        image_hash="h1",
        link="https://wa.me/51987654321",
    )
    ld = params["object_story_spec"]["link_data"]
    assert params["object_story_spec"]["page_id"] == "9"
    assert (ld["image_hash"], ld["message"], ld["name"]) == ("h1", "Pide aquí", "Delivery")
    assert ld["call_to_action"]["type"] == "WHATSAPP_MESSAGE"
    assert params["name"].endswith("v2")


async def test_worker_crea_un_anuncio_por_variante_e_idempotente(plan_repo, settings):
    p = _plan_dom()
    p.channels = [
        Channel(uuid4(), p.id, "INSTAGRAM", "LEADS", "LIFETIME", Decimal("400"), None, NOW, NOW),
        Channel(uuid4(), p.id, "FACEBOOK", "LEADS", "LIFETIME", Decimal("200"), None, NOW, NOW),
    ]
    await plan_repo.add(p)
    payload = {
        "creativo": {"image_hash": "h1", "link": "https://wa.me/51987654321"},
        "anuncios": [
            {
                "tipo_canal": "INSTAGRAM",
                "variante": 1,
                "titular": "A",
                "texto": "t1",
                "cta": "LEARN_MORE",
            },
            {
                "tipo_canal": "INSTAGRAM",
                "variante": 2,
                "titular": "A",
                "texto": "t2",
                "cta": "LEARN_MORE",
            },
            {
                "tipo_canal": "FACEBOOK",
                "variante": 1,
                "titular": "B",
                "texto": "t3",
                "cta": "CONTACT_US",  # destino WhatsApp: botón Contáctanos → wa.me
            },
        ],
    }
    ads, metas = FakeMetaAds(), FakeMetaCampaignRepository()
    await ads.create_adcreative("x", {})  # inicializa contadores del doble
    ads.creatives.clear()
    ads.fail_ad_once = 1  # el primer anuncio falla (transitorio)
    h = LaunchCampaignHandler(plan_repo, metas, ads, settings)
    ev = DomainEvent(p.organization_id, p.id, CAMPAIGN_LAUNCH_REQUESTED, payload)

    first = await h.handle(ev)
    assert not first.ok and first.transient
    second = await h.handle(ev)  # reintento: no duplica campañas, ad sets ni creativos
    assert second.ok
    assert len(ads.campaigns) == 2 and len(ads.adsets) == 2
    assert len(ads.creatives) == 3 and len(ads.ads) == 3
    assert all(a["status"] == "PAUSED" for a in ads.ads)
    rows = list(metas.rows.values())
    assert sorted(len(r.meta_ads) for r in rows) == [1, 2]
    assert plan_repo.plans[p.id].estado == "LANZADO"


async def test_canal_whatsapp_antiguo_se_omite_al_lanzar(plan_repo, settings):
    p = _plan_dom()
    p.channels = [
        Channel(uuid4(), p.id, "INSTAGRAM", "LEADS", "LIFETIME", Decimal("400"), None, NOW, NOW),
        Channel(uuid4(), p.id, "WHATSAPP", "LEADS", "LIFETIME", Decimal("200"), None, NOW, NOW),
    ]
    await plan_repo.add(p)
    payload = {
        "creativo": {"image_hash": "h1", "link": "https://wa.me/51987654321"},
        "anuncios": [
            {
                "tipo_canal": "INSTAGRAM",
                "variante": 1,
                "titular": "A",
                "texto": "t1",
                "cta": "LEARN_MORE",
            },
        ],
    }
    ads, metas = FakeMetaAds(), FakeMetaCampaignRepository()
    out = await LaunchCampaignHandler(plan_repo, metas, ads, settings).handle(
        DomainEvent(p.organization_id, p.id, CAMPAIGN_LAUNCH_REQUESTED, payload)
    )
    assert out.ok
    assert len(ads.campaigns) == 1  # solo Instagram: el canal WhatsApp ya no crea campañas
    assert all("WHATSAPP" not in c["name"] for c in ads.campaigns)
