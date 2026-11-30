"""Agente v2: perfil del negocio, entrevista adaptativa y diagnóstico experto."""

import json

import pytest

from app.modules.agent.diagnosis import Diagnostico, diagnostico_por_reglas
from app.modules.agent.profile import (
    PREGUNTAS,
    BusinessProfile,
    aplicar_respuesta,
    completitud,
    pregunta_por_id,
    siguiente_pregunta,
)
from app.modules.ai.llm import LlmError, LlmResult

API = "/api/v1"


def _json(data: dict) -> LlmResult:
    return LlmResult(parts=[{"text": json.dumps(data)}], input_tokens=500, output_tokens=120)


DIAG_IA = {
    "etapa": "NUEVO",
    "objetivo_marketing": "RECONOCIMIENTO",
    "objetivo_plan": "LEADS",  # el validador lo corrige a ALCANCE
    "resumen": "Pollería nueva en Los Olivos: primero que el barrio la conozca.",
    "embudo": [
        {"fase": "DESCUBRIMIENTO", "objetivo": "RECONOCIMIENTO", "porcentaje": 3, "por_que": "a"},
        {"fase": "CONVERSION", "objetivo": "MENSAJES", "porcentaje": 2, "por_que": "b"},
    ],
    "canales_sugeridos": ["INSTAGRAM", "INSTAGRAM", "WHATSAPP"],
    "presupuesto_minimo_diario_pen": 15,
    "riesgos": ["Pocas fotos de producto"],
    "siguientes_pasos": ["Tomar 3 fotos del pollo"],
}


# ---------------- Perfil (lógica pura) ----------------


def test_perfil_vacio_pregunta_lo_mas_importante_primero():
    p = BusinessProfile()
    assert completitud(p) == 0
    assert siguiente_pregunta(p, []).id == "descripcion"
    assert siguiente_pregunta(p, ["descripcion"]).id == "ubicacion"


def test_preguntas_condicionales():
    p = BusinessProfile()
    p.ubicacion.atiende = "LOCAL"
    ids = [q.id for q in PREGUNTAS if q.condicion == "hace_delivery"]
    assert ids == ["radio"]
    p.descripcion, p.ubicacion.distrito = "x", "Los Olivos"
    assert siguiente_pregunta(p, []).id != "radio"  # no hace delivery → no se pregunta radio
    p.ubicacion.atiende = "DELIVERY"
    assert siguiente_pregunta(p, []).id == "radio"


def test_aplicar_respuestas_estructuradas():
    p = BusinessProfile()
    aplicar_respuesta(p, pregunta_por_id("antiguedad"), "24")
    aplicar_respuesta(p, pregunta_por_id("redes"), "sí")
    aplicar_respuesta(p, pregunta_por_id("clientes_mes"), "51-200")
    assert p.antiguedad_meses == 24
    assert p.presencia.instagram is True and p.presencia.facebook is True
    with pytest.raises(ValueError):
        aplicar_respuesta(p, pregunta_por_id("clientes_mes"), "muchos")


def test_merge_ignora_vacios_y_valida():
    p = BusinessProfile(descripcion="Pollería")
    cambios = p.merge(
        {"descripcion": "", "ubicacion": {"distrito": "Los Olivos", "radio_km": None}}
    )
    assert cambios == ["ubicacion.distrito"]
    assert p.descripcion == "Pollería"


# ---------------- Diagnóstico por reglas ----------------


def test_quiero_hacerme_conocido_negocio_nuevo():
    p = BusinessProfile(objetivo_texto="quiero hacerme más conocido", antiguedad_meses=3)
    d = diagnostico_por_reglas(p)
    assert (d.etapa, d.objetivo_marketing, d.objetivo_plan) == (
        "NUEVO",
        "RECONOCIMIENTO",
        "ALCANCE",
    )
    assert sum(f.porcentaje for f in d.embudo) == pytest.approx(100)


def test_negocio_consolidado_conocido_pasa_a_ventas():
    p = BusinessProfile(objetivo_texto="quiero hacerme más conocido", ventas_mes="> S/ 100k")
    d = diagnostico_por_reglas(p)
    assert d.etapa == "CONSOLIDADO"
    assert d.objetivo_marketing == "VENTAS" and d.objetivo_plan == "CONVERSIONES"


def test_diagnostico_ia_normaliza_y_corrige_objetivo_plan():
    d = Diagnostico.model_validate({**DIAG_IA, "origen": "IA"})
    assert d.objetivo_plan == "ALCANCE"
    assert [f.porcentaje for f in d.embudo] == [60.0, 40.0]
    assert d.canales_sugeridos == ["INSTAGRAM"]  # WHATSAPP ya no es canal: se descarta


# ---------------- API: entrevista completa ----------------


def test_entrevista_extrae_del_primer_mensaje_y_salta_preguntas(client, auth, org, llm, ai_repo):
    llm.script = [
        _json(
            {
                "descripcion": "Pollería familiar con delivery",
                "antiguedad_meses": 24,
                "ubicacion": {"distrito": "Los Olivos", "ciudad": "Lima", "atiende": "AMBOS"},
            }
        )
    ]
    res = client.post(
        f"{API}/agente/sesiones",
        json={
            "mensaje": "Quiero hacerme más conocido. Tengo una pollería en Los Olivos hace 2 años"
        },
        headers=auth,
    )
    assert res.status_code == 201, res.text
    s = res.json()
    assert s["estado"] == "DESCUBRIR"
    # Ya sabe descripción, ubicación, modo de atención y antigüedad → pregunta el radio.
    assert s["pregunta"]["id"] == "radio"
    assert s["completitud"] > 0.3
    assert ai_repo.usage[-1].feature == "entrevista"
    perfil = client.get(f"{API}/perfil-negocio", headers=auth).json()
    assert perfil["perfil"]["ubicacion"]["distrito"] == "Los Olivos"
    assert perfil["perfil"]["objetivo_texto"].startswith("Quiero hacerme")


def test_entrevista_hasta_diagnostico_con_ia(client, auth, org, llm, ai_repo, plan):
    llm.script = [_json({"descripcion": "Pollería", "ubicacion": {"distrito": "Los Olivos"}})]
    s = client.post(
        f"{API}/agente/sesiones",
        json={"mensaje": "quiero vender más", "plan_id": plan["id"]},
        headers=auth,
    ).json()
    respuestas = {
        "atiende": "LOCAL",
        "antiguedad": 3,
        "clientes_mes": "1-50",
        "redes": "no",
        "whatsapp": "sí",
        "ventas_mes": "< S/ 5k",
    }
    llm.script = [_json(DIAG_IA)]
    for _ in range(10):
        if s["estado"] != "DESCUBRIR":
            break
        q = s["pregunta"]
        if q["tipo"] == "texto":
            llm.script.insert(0, _json({"clientes": {"perfil": "familias del barrio"}}))
            body = {"pregunta_id": q["id"], "texto": "Familias del barrio que nos recomiendan"}
        else:
            body = {"pregunta_id": q["id"], "valor": respuestas[q["id"]]}
        r = client.post(f"{API}/agente/sesiones/{s['id']}/respuestas", json=body, headers=auth)
        assert r.status_code == 200, r.text
        s = r.json()
    assert s["estado"] == "DIAGNOSTICADO"
    assert s["preguntas_hechas"] <= 6
    d = s["diagnostico"]
    assert d["origen"] == "IA" and d["objetivo_plan"] == "ALCANCE"
    assert s["mensajes"][-1]["tipo"] == "diagnostico"
    assert ai_repo.usage[-1].feature == "diagnostico"
    # Una sesión diagnosticada no acepta más respuestas.
    again = client.post(
        f"{API}/agente/sesiones/{s['id']}/respuestas", json={"valor": "x"}, headers=auth
    )
    assert again.status_code == 409


def test_si_la_ia_falla_diagnostica_por_reglas(client, auth, org, llm):
    llm.script = [LlmError("caído")]
    s = client.post(
        f"{API}/agente/sesiones", json={"mensaje": "quiero hacerme conocido"}, headers=auth
    ).json()
    llm.script = [LlmError("caído")]
    fin = client.post(f"{API}/agente/sesiones/{s['id']}/finalizar", headers=auth).json()
    assert fin["estado"] == "DIAGNOSTICADO"
    assert fin["diagnostico"]["origen"] == "REGLAS"
    assert fin["diagnostico"]["objetivo_marketing"] == "RECONOCIMIENTO"


def test_respuesta_invalida_400(client, auth, org, llm):
    llm.script = [_json({})]
    s = client.post(f"{API}/agente/sesiones", json={"mensaje": "hola qué tal"}, headers=auth).json()
    r = client.post(
        f"{API}/agente/sesiones/{s['id']}/respuestas",
        json={"pregunta_id": "clientes_mes", "valor": "muchísimos"},
        headers=auth,
    )
    assert r.status_code == 400


def test_sesion_de_otra_organizacion_404(client, auth, auth_b, org, llm):
    llm.script = [_json({})]
    s = client.post(f"{API}/agente/sesiones", json={"mensaje": "hola qué tal"}, headers=auth).json()
    client.post(f"{API}/organizaciones", json={"nombre": "B"}, headers=auth_b)
    assert client.get(f"{API}/agente/sesiones/{s['id']}", headers=auth_b).status_code == 404


def test_editar_perfil_manual(client, auth, org):
    res = client.put(
        f"{API}/perfil-negocio",
        json={
            "descripcion": "Cevichería",
            "ubicacion": {"distrito": "Miraflores", "atiende": "LOCAL"},
        },
        headers=auth,
    )
    assert res.status_code == 200
    assert res.json()["version"] == 1
    assert "Miraflores" in res.json()["resumen"]


# ---------------- La propuesta usa el perfil y el diagnóstico ----------------


def test_propuesta_recibe_perfil_y_diagnostico(client, auth, plan, llm):
    from tests.test_ai import _guion_ok

    llm.script = [_json({"descripcion": "Pollería", "ubicacion": {"distrito": "Los Olivos"}})]
    s = client.post(
        f"{API}/agente/sesiones", json={"mensaje": "quiero hacerme conocido"}, headers=auth
    ).json()
    llm.script = [_json(DIAG_IA)]
    client.post(f"{API}/agente/sesiones/{s['id']}/finalizar", headers=auth)

    llm.script = _guion_ok()
    res = client.post(f"{API}/planes/{plan['id']}/propuesta", headers=auth)
    assert res.status_code == 200
    primer_turno = [r for r in llm.requests if r["tools"]][-3]["text"]
    assert "Perfil del negocio" in primer_turno and "Los Olivos" in primer_turno
    assert "Diagnóstico previo: etapa NUEVO" in primer_turno
