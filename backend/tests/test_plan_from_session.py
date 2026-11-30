"""El asistente pregunta presupuesto y duración y crea el plan COMPLETO al terminar."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.modules.agent.campaign import resolver_campana
from app.modules.ai import service as ai_service
from tests.test_agent import DIAG_IA, _json
from tests.test_ai import _guion_ok

API = "/api/v1"
PERFIL_COMPLETO = {
    "descripcion": "Pollería familiar con delivery",
    "ubicacion": {"distrito": "Los Olivos", "ciudad": "Lima", "atiende": "AMBOS", "radio_km": 3},
    "antiguedad_meses": 24,
    "clientes": {"clientes_mes": "100-500", "perfil": "familias del barrio"},
    "presencia": {"instagram": True, "facebook": True, "seguidores": "100-1000"},
    "ventas_mes": "5000-20000",
}


@pytest.fixture(autouse=True)
def _sin_limite_de_propuestas():
    """El límite de 10 propuestas/min por usuario se acumula entre pruebas: se reinicia."""
    ai_service._limiters.clear()
    yield
    ai_service._limiters.clear()


# ---------------- Reglas de la campaña ----------------


def test_sin_datos_propone_duracion_y_presupuesto_minimo():
    hoy = date(2026, 11, 29)
    c = resolver_campana({}, minimo_diario_diag=10, hoy=hoy)
    assert c.fecha_inicio == hoy + timedelta(days=1)
    assert (c.fecha_fin - c.fecha_inicio).days + 1 == 14
    assert c.presupuesto == Decimal("140")  # S/ 5/día × 2 canales × 14 días
    assert any("Presupuesto" in x for x in c.supuestos)
    assert any("Duración" in x for x in c.supuestos)


def test_presupuesto_bajo_se_sube_al_minimo_y_lo_explica():
    c = resolver_campana({"presupuesto": 50, "dias": 7}, minimo_diario_diag=None)
    assert c.presupuesto == Decimal("70")
    assert any("subí de S/ 50" in x for x in c.supuestos)


def test_respeta_lo_que_dijo_el_usuario():
    c = resolver_campana({"presupuesto": 600, "dias": 30}, minimo_diario_diag=15)
    assert c.presupuesto == Decimal("600.00")
    assert (c.fecha_fin - c.fecha_inicio).days + 1 == 30
    assert not any("Presupuesto" in x or "Duración" in x for x in c.supuestos)


# ---------------- Flujo completo por la API ----------------


def _entrevista_completa(client, auth, llm, presupuesto="600", dias="14"):
    llm.script = [_json(PERFIL_COMPLETO)]
    s = client.post(
        f"{API}/agente/sesiones", json={"mensaje": "quiero más pedidos"}, headers=auth
    ).json()
    # Con el negocio ya conocido, el asistente pregunta por la campaña.
    assert s["pregunta"]["id"] == "presupuesto"
    s = client.post(
        f"{API}/agente/sesiones/{s['id']}/respuestas",
        json={"pregunta_id": "presupuesto", "texto": f"unos {presupuesto} soles"},
        headers=auth,
    ).json()
    assert s["pregunta"]["id"] == "duracion"
    llm.script = [_json(DIAG_IA)]
    s = client.post(
        f"{API}/agente/sesiones/{s['id']}/respuestas",
        json={"pregunta_id": "duracion", "valor": dias},
        headers=auth,
    ).json()
    assert s["estado"] == "DIAGNOSTICADO"
    return s


def test_crear_plan_completo_desde_la_entrevista(client, auth, org, llm):
    s = _entrevista_completa(client, auth, llm)
    llm.script = _guion_ok()
    r = client.post(f"{API}/agente/sesiones/{s['id']}/crear-plan", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    plan = body["plan"]
    assert plan["estado"] == "OPTIMIZADO"  # propuesta aplicada + optimizado
    assert plan["presupuesto_total"] == 600
    assert plan["objetivo"] == "ALCANCE"  # deriva del diagnóstico
    assert plan["descripcion_negocio"] == "Pollería familiar con delivery"
    inicio, fin = date.fromisoformat(plan["fecha_inicio"]), date.fromisoformat(plan["fecha_fin"])
    assert (fin - inicio).days + 1 == 14
    assert {c["tipo_canal"] for c in plan["canales"]} <= {"FACEBOOK", "INSTAGRAM"}
    assert round(sum(c["presupuesto_asignado"] for c in plan["canales"]), 2) == 600
    assert body["nuevo"] is True and body["pendientes"] == []
    # La propuesta quedó guardada y aplicada.
    prop = client.get(f"{API}/planes/{plan['id']}/propuesta", headers=auth).json()
    assert prop["aplicada"]  # fecha en que se aplicó
    # Idempotente: otra llamada devuelve el mismo plan.
    again = client.post(f"{API}/agente/sesiones/{s['id']}/crear-plan", headers=auth).json()
    assert again["plan"]["id"] == plan["id"] and again["nuevo"] is False


def test_terminar_antes_usa_valores_recomendados(client, auth, org, llm):
    llm.script = [_json({"descripcion": "Tortas personalizadas"})]
    s = client.post(
        f"{API}/agente/sesiones", json={"mensaje": "quiero vender más tortas"}, headers=auth
    ).json()
    llm.script = [_json(DIAG_IA)]
    s = client.post(f"{API}/agente/sesiones/{s['id']}/finalizar", headers=auth).json()
    llm.script = _guion_ok()
    body = client.post(f"{API}/agente/sesiones/{s['id']}/crear-plan", headers=auth).json()
    assert body["plan"]["presupuesto_total"] > 0
    assert any("Presupuesto" in x for x in body["supuestos"])
    assert any("Inicio" in x for x in body["supuestos"])


def test_crear_plan_antes_de_terminar_409(client, auth, org, llm):
    llm.script = [_json({})]
    s = client.post(
        f"{API}/agente/sesiones", json={"mensaje": "hola, quiero vender"}, headers=auth
    ).json()
    r = client.post(f"{API}/agente/sesiones/{s['id']}/crear-plan", headers=auth)
    assert r.status_code == 409


def test_si_la_ia_falla_el_plan_igual_queda_configurado(client, auth, org, llm):
    from app.modules.ai.llm import LlmError

    s = _entrevista_completa(client, auth, llm, presupuesto="0", dias="7")
    llm.script = [LlmError("caído")] * 10
    body = client.post(f"{API}/agente/sesiones/{s['id']}/crear-plan", headers=auth).json()
    plan = body["plan"]
    assert plan["estado"] == "OPTIMIZADO"  # propuesta base (plantilla) + optimizado
    assert plan["canales"]
    assert body["pendientes"]  # se explica que se usó la propuesta base
