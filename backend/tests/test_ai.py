"""Agente de propuesta con IA: herramientas, salida validada, respaldo, caché, límites y uso."""

import json
from decimal import Decimal

import pytest

from app.modules.ai.llm import LlmError, LlmResult, cost_usd
from app.modules.ai.proposal import CanalPropuesto, Propuesta, Publico, plantilla
from tests.conftest import PLAN_OK

BASE = "/api/v1/planes"

PROPUESTA_JSON = {
    "resumen": "Priorizar Instagram y WhatsApp para pedidos de delivery.",
    "canales": [
        {
            "tipo_canal": "INSTAGRAM",
            "objetivo": "LEADS",
            "porcentaje": 50,
            "justificacion": "Público joven del distrito",
            "textos": [
                "¿Antojo de pollo a la brasa? En Los Olivos lo preparamos al carbón como en "
                "casa. Pide hoy y recíbelo calientito en tu puerta en 30 minutos.",
                "Reúne a tu familia este fin de semana con un pollo jugoso y papas crocantes. "
                "Somos la pollería del barrio desde 2015: haz tu pedido ahora.",
            ],
            "titular": "Pollo a la brasa en Los Olivos",
            "descripcion": "Delivery en 30 minutos",
        },
        {
            "tipo_canal": "WHATSAPP",
            "objetivo": "LEADS",
            "porcentaje": 30,
            "justificacion": "Pedidos directos",
            "textos": ["Haz tu pedido por WhatsApp"],
        },
        {
            "tipo_canal": "FACEBOOK",
            "objetivo": "ALCANCE",
            "porcentaje": 20,
            "justificacion": "Familias",
            "textos": [
                "La pollería del barrio que tus vecinos recomiendan: carbón de verdad, porciones "
                "generosas y atención cercana. Conócenos y pide tu favorito hoy."
            ],
            "titular": "La pollería del barrio",
            "descripcion": "Los Olivos, Lima",
        },
    ],
    "publico": {
        "edad_min": 20,
        "edad_max": 50,
        "ubicaciones": ["Los Olivos, Lima"],
        "intereses": ["comida"],
    },
    "recomendaciones": ["Publicar de 6 a 9 pm"],
}


def _guion_ok() -> list:
    """perfil_rubro → simular_distribucion → texto → JSON final."""
    return [
        LlmResult(
            parts=[{"functionCall": {"name": "perfil_rubro", "args": {}}}],
            input_tokens=300,
            output_tokens=10,
        ),
        LlmResult(
            parts=[
                {
                    "functionCall": {
                        "name": "simular_distribucion",
                        "args": {
                            "canales": [
                                {"tipo_canal": "INSTAGRAM", "objetivo": "LEADS"},
                                {"tipo_canal": "WHATSAPP", "objetivo": "LEADS"},
                            ]
                        },
                    }
                }
            ],
            input_tokens=400,
            output_tokens=20,
        ),
        LlmResult(
            parts=[{"text": "Listo, tengo la información."}], input_tokens=500, output_tokens=15
        ),
        LlmResult(
            parts=[{"text": json.dumps(PROPUESTA_JSON)}], input_tokens=600, output_tokens=300
        ),
        # Crítico (rúbrica): aprueba → no hay iteraciones de corrección.
        LlmResult(
            parts=[{"text": json.dumps({"puntaje": 8.5, "problemas": []})}],
            input_tokens=200,
            output_tokens=50,
        ),
    ]


# ---------------- Propuesta (modelo puro) ----------------


def test_propuesta_normaliza_duplicados_y_porcentajes():
    p = Propuesta.model_validate(
        {
            **PROPUESTA_JSON,
            "canales": [
                {**PROPUESTA_JSON["canales"][0], "porcentaje": 30},
                {**PROPUESTA_JSON["canales"][0], "porcentaje": 99},  # duplicado → se ignora
                {**PROPUESTA_JSON["canales"][1], "porcentaje": 30},
            ],
        }
    )
    # El canal WHATSAPP (propuestas antiguas) se descarta: ya no es un canal.
    assert [c.tipo_canal for c in p.canales] == ["INSTAGRAM"]
    assert sum(c.porcentaje for c in p.canales) == pytest.approx(100)


@pytest.mark.parametrize("total", ["600", "333.33", "1000.01"])
def test_montos_suman_exacto(total):
    p = Propuesta.model_validate(PROPUESTA_JSON)
    assert sum(p.montos(Decimal(total)).values()) == Decimal(total)


def test_plantilla_respaldo_valida():
    p = plantilla(
        negocio="Don Pepe",
        objetivo="LEADS",
        industry_code="restaurante",
        weights={"FACEBOOK": 0.3, "INSTAGRAM": 0.45, "WHATSAPP": 0.25},
    )
    assert {c.tipo_canal for c in p.canales} == {"FACEBOOK", "INSTAGRAM"}


def test_costo_por_tokens(settings):
    assert cost_usd(settings, 1_000_000, 1_000_000) == pytest.approx(0.30 + 2.50)


# ---------------- Endpoint + agente ----------------


def test_propuesta_con_ia_usa_herramientas_y_registra_uso(client, auth, plan, llm, ai_repo):
    llm.script = _guion_ok()
    res = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["origen"] == "IA"
    assert body["modelo"] == "fake-gemini"
    assert body["propuesta"]["canales"][0]["tipo_canal"] == "INSTAGRAM"
    # 3 turnos con herramientas + 1 final con esquema JSON
    assert [r["tools"] for r in llm.requests] == [True, True, True, False, False]
    assert llm.requests[-2]["schema"] and llm.requests[-1]["schema"]
    u = ai_repo.usage[-1]
    assert (u.status, u.llm_calls, u.input_tokens, u.output_tokens) == ("OK", 5, 2000, 395)
    assert u.cost_usd == pytest.approx(2000 / 1e6 * 0.30 + 395 / 1e6 * 2.50)


def test_misma_entrada_sale_de_cache_sin_tokens(client, auth, plan, llm, ai_repo):
    llm.script = _guion_ok()
    first = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth).json()
    second = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth).json()
    assert second["id"] == first["id"]
    assert ai_repo.usage[-1].status == "CACHE"
    assert len(llm.requests) == 5  # no hubo nuevas llamadas al modelo


def test_si_el_modelo_falla_usa_plantilla(client, auth, plan, llm, ai_repo):
    llm.script = [LlmError("Vertex AI 503", transient=True)]
    res = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth)
    assert res.status_code == 200
    assert res.json()["origen"] == "PLANTILLA"
    assert ai_repo.usage[-1].status == "FALLBACK"
    assert "503" in ai_repo.usage[-1].error


def test_json_invalido_del_modelo_usa_plantilla(client, auth, plan, llm, ai_repo):
    llm.script = [LlmResult(parts=[{"text": "ok"}]), LlmResult(parts=[{"text": "{no es json"}])]
    res = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth)
    assert res.json()["origen"] == "PLANTILLA"
    assert ai_repo.usage[-1].status == "FALLBACK"


def test_sin_ia_configurada_usa_plantilla(app, client, auth, plan, ai_repo):
    from app.modules.ai.router import get_llm

    app.dependency_overrides[get_llm] = lambda: None
    res = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth)
    assert res.json()["origen"] == "PLANTILLA"
    assert ai_repo.usage[-1].error == "IA no configurada"


def test_limite_por_usuario_429(client, auth, plan, llm, settings, monkeypatch):
    import app.modules.ai.service as svc

    monkeypatch.setattr(svc, "_limiters", {})
    settings.ai_rate_per_minute = 1
    llm.script = [LlmError("x")] * 5
    assert client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth).status_code == 200
    # Cambia la entrada (otra descripción) para no salir de caché.
    client.put(
        f"{BASE}/{plan['id']}", json={**PLAN_OK, "descripcion_negocio": "otra"}, headers=auth
    )
    res = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth)
    assert res.status_code == 429
    assert res.json()["error"] == "RATE_LIMITED"


# ---------------- Aplicar ----------------


def test_aplicar_reemplaza_canales_con_suma_exacta(client, auth, plan, llm):
    client.post(
        f"{BASE}/{plan['id']}/canales",
        json={"tipo_canal": "FACEBOOK", "presupuesto_asignado": 500},
        headers=auth,
    )
    llm.script = _guion_ok()
    prop = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth).json()
    res = client.post(f"{BASE}/{plan['id']}/propuesta/{prop['id']}/aplicar", headers=auth)
    assert res.status_code == 200, res.text
    canales = {c["tipo_canal"]: c["presupuesto_asignado"] for c in res.json()["canales"]}
    # IG 50 % y FB 20 % (WHATSAPP descartado) → 71,4 % / 28,6 % de 600.
    assert canales == {"INSTAGRAM": 428.4, "FACEBOOK": 171.6}
    assert sum(canales.values()) == pytest.approx(600)
    assert res.json()["estado"] == "BORRADOR"
    assert client.get(f"{BASE}/{plan['id']}/propuesta", headers=auth).json()["aplicada"]


def test_aplicar_propuesta_de_otro_plan_404(client, auth, plan, llm):
    llm.script = _guion_ok()
    prop = client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth).json()
    otro = client.post(BASE, json={**PLAN_OK, "nombre": "Otro"}, headers=auth).json()
    res = client.post(f"{BASE}/{otro['id']}/propuesta/{prop['id']}/aplicar", headers=auth)
    assert res.status_code == 404


def test_ultima_propuesta_404_si_no_hay(client, auth, plan):
    assert client.get(f"{BASE}/{plan['id']}/propuesta", headers=auth).status_code == 404


# ---------------- Uso y consumo ----------------


def test_uso_resume_tokens_y_costo_en_soles(client, auth, plan, llm):
    llm.script = _guion_ok()
    client.post(f"{BASE}/{plan['id']}/propuesta", headers=auth)
    res = client.get("/api/v1/uso", headers=auth)
    assert res.status_code == 200
    t = res.json()["totales"]
    assert t["solicitudes"] == 1
    assert t["tokens_entrada"] == 2000
    assert t["costo_pen"] == pytest.approx(round(t["costo_usd"] * 3.75, 4))


def test_uso_rango_invalido_400(client, auth, org):
    res = client.get("/api/v1/uso?desde=2026-12-01&hasta=2026-11-01", headers=auth)
    assert res.status_code == 400


# ---------------- Límite global de la API ----------------


def test_rate_limit_global_429_y_health_exento(settings, ec_key, make_token):
    from fastapi.testclient import TestClient

    from app.core.security import get_token_verifier
    from app.main import create_app
    from app.modules.organizations.deps import get_org_repository
    from tests.conftest import StaticKeyVerifier
    from tests.fakes import FakeOrganizationRepository

    settings.app_role = "api"
    settings.api_rate_per_minute = 3
    app = create_app(settings)
    # Sin esto se construye el verificador real (requiere SUPABASE_URL, ausente en CI).
    app.dependency_overrides[get_token_verifier] = lambda: StaticKeyVerifier(
        settings, ec_key.public_key()
    )
    # Y sin esto /industrias consultaría la BD real (DATABASE_URL de .env en local).
    app.dependency_overrides[get_org_repository] = FakeOrganizationRepository
    with TestClient(app) as c:
        h = {"Authorization": f"Bearer {make_token()}"}
        codes = [c.get("/api/v1/industrias", headers=h).status_code for _ in range(4)]
        assert codes[-1] == 429
        assert all(c.get("/health").status_code == 200 for _ in range(5))


def test_publico_corrige_rango_invertido():
    p = Publico(edad_min=50, edad_max=20, ubicaciones=["Lima"])
    assert (p.edad_min, p.edad_max) == (20, 50)
    assert CanalPropuesto(
        tipo_canal="FACEBOOK", objetivo="LEADS", porcentaje=10, justificacion="x", textos=["  "]
    ).textos == ["Conoce nuestra propuesta"]
