"""Landings por intención, formulario de contactos, utm y firma de R2."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from app.modules.adaptive.engine import InsightRow
from app.modules.adaptive.service import sumar_leads
from app.modules.landings.render import render_landing
from app.modules.landings.repository import parse_utm_content
from app.modules.landings.storage import sign_put
from app.modules.meta.mapping import with_utm
from app.modules.plans.domain import Channel

BASE = "/api/v1/planes"
PUBLIC = "/api/v1/public/landings"


def _plan(client, auth, **cambios):
    body = {
        "nombre": "Pollo familiar",
        "objetivo": "LEADS",
        "presupuesto_total": 600,
        "fecha_inicio": "2026-12-01",
        "fecha_fin": "2026-12-24",
        "descripcion_negocio": "Pollo a la brasa familiar con delivery",
        **cambios,
    }
    r = client.post(BASE, json=body, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def test_crea_y_publica_landing_y_la_usa_como_destino(client, auth, org, publisher):
    p = _plan(client, auth)
    r = client.post(f"{BASE}/{p['id']}/landing", headers=auth)
    assert r.status_code == 200, r.text
    landing = r.json()
    assert landing["estado"] == "PUBLISHED" and landing["objetivo"] == "LEADS"
    assert landing["url"].startswith("https://adaptads-landings.adaptads.workers.dev/")
    assert landing["formulario"] is True
    html, ctype = publisher.objects[f"landings/{landing['slug']}/index.html"]
    assert ctype.startswith("text/html")
    assert b"cf-turnstile" in html and b"/public/landings/" in html
    prev = client.get(f"{BASE}/{p['id']}/creativos", headers=auth).json()
    assert prev["destino_tipo"] == "LANDING" and prev["destino_url"] == landing["url"]


def test_misma_intencion_reutiliza_url_y_otro_objetivo_crea_otra(client, auth, org):
    a = _plan(client, auth)
    b = _plan(client, auth, nombre="Otro plan, misma oferta")
    c = _plan(client, auth, objetivo="TRAFICO")
    la = client.post(f"{BASE}/{a['id']}/landing", headers=auth).json()
    lb = client.post(f"{BASE}/{b['id']}/landing", headers=auth).json()
    lc = client.post(f"{BASE}/{c['id']}/landing", headers=auth).json()
    assert la["url"] == lb["url"] and lb["version"] == 2  # misma intención → misma URL
    assert lc["url"] != la["url"] and lc["objetivo"] == "VENTAS"


def test_sin_configuracion_de_landings_422(client, auth, org, settings):
    settings.landing_base_url = ""
    p = _plan(client, auth)
    r = client.post(f"{BASE}/{p['id']}/landing", headers=auth)
    assert r.status_code == 422 and r.json()["rule"] == "LANDINGS_NOT_CONFIGURED"


def test_fallo_de_r2_no_cambia_el_destino(client, auth, org, publisher):
    publisher.fail = True
    p = _plan(client, auth)
    r = client.post(f"{BASE}/{p['id']}/landing", headers=auth)
    assert r.status_code == 422 and r.json()["rule"] == "LANDING_PUBLISH_FAILED"
    prev = client.get(f"{BASE}/{p['id']}/creativos", headers=auth).json()
    assert prev["destino_tipo"] != "LANDING"


def test_formulario_guarda_contacto_con_utm_y_redirige(client, auth, org, landing_repo, turnstile):
    p = _plan(client, auth)
    landing = client.post(f"{BASE}/{p['id']}/landing", headers=auth).json()
    r = client.post(
        f"{PUBLIC}/{landing['slug']}/leads",
        data={
            "nombre": "Ana",
            "telefono": "987 654 321",
            "mensaje": "Quiero 2 pollos",
            "utm_campaign": p["id"],
            "utm_content": "FACEBOOK-v2",
            "cf-turnstile-response": "tok",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"].endswith("?gracias=1#gracias")
    lead = landing_repo.leads[0]
    assert lead.telefono == "987654321" and lead.plan_id == UUID(p["id"])
    leads = client.get(f"{BASE}/{p['id']}/leads", headers=auth).json()
    assert leads[0]["anuncio"] == "FACEBOOK-v2"


def test_formulario_sin_captcha_valido_no_guarda(client, auth, org, landing_repo, turnstile):
    turnstile.ok = False
    p = _plan(client, auth)
    landing = client.post(f"{BASE}/{p['id']}/landing", headers=auth).json()
    r = client.post(
        f"{PUBLIC}/{landing['slug']}/leads",
        data={"nombre": "Bot", "telefono": "999999999", "cf-turnstile-response": "x"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and "error=captcha" in r.headers["location"]
    assert landing_repo.leads == []


def test_formulario_utm_de_otra_organizacion_no_se_atribuye(client, auth, org, landing_repo):
    p = _plan(client, auth)
    landing = client.post(f"{BASE}/{p['id']}/landing", headers=auth).json()
    client.post(
        f"{PUBLIC}/{landing['slug']}/leads",
        data={
            "nombre": "Ana",
            "telefono": "987654321",
            "utm_campaign": str(uuid4()),
            "cf-turnstile-response": "tok",
        },
        follow_redirects=False,
    )
    assert landing_repo.leads[0].plan_id is None


def test_formulario_landing_inexistente_404(client):
    r = client.post(f"{PUBLIC}/no-existe-123/leads", data={"nombre": "x", "telefono": "1"})
    assert r.status_code == 404


def test_render_escapa_contenido():
    html = render_landing(
        {
            "negocio": "<script>alert(1)</script>",
            "titular": 'Oferta "especial"',
            "texto": "Hola & bienvenidos",
            "puntos": ["<b>x</b>"],
            "formulario": True,
            "form_action": "https://api.test/x",
        }
    )
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html and "&lt;b&gt;x&lt;/b&gt;" in html


def test_utm_por_anuncio_y_whatsapp_intacto():
    class P:
        id = UUID("11111111-1111-1111-1111-111111111111")

    ch = Channel(
        id=uuid4(),
        plan_id=P.id,
        tipo_canal="INSTAGRAM",
        objetivo="LEADS",
        budget_type="LIFETIME",
        presupuesto_asignado=Decimal("1"),
        alcance_estimado=None,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    url = with_utm("https://x.workers.dev/slug", P, ch, 2)
    assert "utm_content=INSTAGRAM-v2" in url and f"utm_campaign={P.id}" in url
    assert with_utm("https://wa.me/51987654321", P, ch, 1) == "https://wa.me/51987654321"
    assert parse_utm_content("INSTAGRAM-v2") == ("INSTAGRAM", 2)
    assert parse_utm_content("basura") is None


def test_leads_de_la_landing_suman_resultados():
    d = date(2026, 12, 5)
    rows = [InsightRow("FACEBOOK", 1, d, 1000, 10, Decimal("10"), 2)]
    out = sumar_leads(rows, {("FACEBOOK", 1, d): 3})
    assert out[0].resultados == 5


def test_firma_sigv4_estable():
    h = sign_put(
        host="acc.r2.cloudflarestorage.com",
        path="/b/landings/x/index.html",
        payload=b"hola",
        content_type="text/html",
        access_key="AK",
        secret_key="SK",  # noqa: S106
        now=datetime(2026, 11, 24, 12, 0, tzinfo=UTC),
    )
    assert h["x-amz-date"] == "20261124T120000Z"
    assert h["authorization"].startswith(
        "AWS4-HMAC-SHA256 Credential=AK/20261124/auto/s3/aws4_request, "
        "SignedHeaders=content-type;host;x-amz-content-sha256;x-amz-date, Signature="
    )


def test_token_largo_de_turnstile_llega_completo(client, auth, org, turnstile):
    p = _plan(client, auth)
    landing = client.post(f"{BASE}/{p['id']}/landing", headers=auth).json()
    token = "t" * 2048  # los tokens reales superan los 1.000 caracteres
    r = client.post(
        f"{PUBLIC}/{landing['slug']}/leads",
        data={"nombre": "Ana", "telefono": "987654321", "cf-turnstile-response": token},
        follow_redirects=False,
    )
    assert r.status_code == 303 and "gracias=1" in r.headers["location"]
    assert turnstile.tokens[-1] == token


def test_landing_espera_el_captcha_y_muestra_errores(client, auth, org, publisher):
    p = _plan(client, auth, nombre="interno-123", descripcion_negocio="tortas personalizadas")
    landing = client.post(f"{BASE}/{p['id']}/landing", headers=auth).json()
    html = publisher.objects[f"landings/{landing['slug']}/index.html"][0].decode()
    assert 'id="enviar" class="btn alt" type="submit" disabled' in html
    assert 'data-callback="adaptadsOk"' in html and 'id="error"' in html
    assert "<h1>Tortas personalizadas</h1>" in html and "interno-123" not in html


def test_visita_directa_a_la_landing_aparece_en_el_plan(client, auth, org, landing_repo):
    p = _plan(client, auth)
    landing = client.post(f"{BASE}/{p['id']}/landing", headers=auth).json()
    client.post(
        f"{PUBLIC}/{landing['slug']}/leads",
        data={"nombre": "Directo", "telefono": "987654321", "cf-turnstile-response": "tok"},
        follow_redirects=False,
    )
    assert landing_repo.leads[0].plan_id is None  # no vino de un anuncio
    leads = client.get(f"{BASE}/{p['id']}/leads", headers=auth).json()
    assert [x["nombre"] for x in leads] == ["Directo"] and leads[0]["anuncio"] is None


def test_titulo_largo_se_corta_en_palabra_completa(client, auth, org, publisher):
    larga = "Paquetes de carteras con accesorios para personalizar y billetera del mismo diseño"
    p = _plan(client, auth, descripcion_negocio=larga * 2)
    landing = client.post(f"{BASE}/{p['id']}/landing", headers=auth).json()
    html = publisher.objects[f"landings/{landing['slug']}/index.html"][0].decode()
    h1 = html.split("<h1>")[1].split("</h1>")[0]
    assert len(h1) <= 80 and h1.endswith("…") and not h1.endswith(" …")
