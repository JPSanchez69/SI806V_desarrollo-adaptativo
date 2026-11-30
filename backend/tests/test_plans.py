"""Casos de prueba del documento base (T1–T5) + contrato de docs/03 (T6–T8)."""

from tests.conftest import PLAN_OK

BASE = "/api/v1/planes"


# ---------- T1: creación ----------


def test_t1_crear_plan_201(client, auth, plan):
    assert plan["estado"] == "BORRADOR"
    assert plan["moneda"] == "PEN"  # heredada de la organización
    assert plan["presupuesto_total"] == 600
    assert plan["presupuesto_disponible"] == 600
    detalle = client.get(f"{BASE}/{plan['id']}", headers=auth)
    assert detalle.status_code == 200
    assert detalle.json()["nombre"] == "Campaña Navidad"


def test_listar_planes_paginado(client, auth, plan):
    client.post(BASE, json={**PLAN_OK, "nombre": "Otro"}, headers=auth)
    res = client.get(f"{BASE}?size=1", headers=auth).json()
    assert res["total"] == 2
    assert len(res["items"]) == 1
    assert client.get(f"{BASE}?estado=OPTIMIZADO", headers=auth).json()["total"] == 0


# ---------- T5 / validaciones: 400 ----------


def test_t5_campos_vacios_o_tipos_incorrectos_400(client, auth, org):
    res = client.post(
        BASE, json={"nombre": "", "objetivo": "X", "presupuesto_total": "abc"}, headers=auth
    )
    assert res.status_code == 400
    campos = {d["field"] for d in res.json()["details"]}
    assert {"nombre", "objetivo", "presupuesto_total"} <= campos


def test_presupuesto_negativo_400(client, auth, org):
    res = client.post(BASE, json={**PLAN_OK, "presupuesto_total": -10}, headers=auth)
    assert res.status_code == 400


def test_fecha_fin_anterior_400(client, auth, org):
    res = client.post(
        BASE,
        json={**PLAN_OK, "fecha_inicio": "2026-12-10", "fecha_fin": "2026-12-01"},
        headers=auth,
    )
    assert res.status_code == 400


# ---------- T4: 404 ----------


def test_t4_plan_inexistente_404(client, auth, org):
    res = client.get(f"{BASE}/99999999-9999-9999-9999-999999999999", headers=auth)
    assert res.status_code == 404


def test_t7_plan_de_otra_organizacion_404(client, auth, auth_b, plan):
    client.post("/api/v1/organizaciones", json={"nombre": "Org B"}, headers=auth_b)
    assert client.get(f"{BASE}/{plan['id']}", headers=auth_b).status_code == 404


def test_id_no_uuid_400(client, auth, org):
    assert client.get(f"{BASE}/99999", headers=auth).status_code == 400


# ---------- Canales y T3: 422 BUDGET_EXCEEDED ----------


def _canal(client, auth, plan_id, tipo, monto, **extra):
    return client.post(
        f"{BASE}/{plan_id}/canales",
        json={"tipo_canal": tipo, "presupuesto_asignado": monto, **extra},
        headers=auth,
    )


def test_agregar_canales_dentro_del_presupuesto(client, auth, plan):
    assert _canal(client, auth, plan["id"], "FACEBOOK", 300).status_code == 201
    res = _canal(client, auth, plan["id"], "INSTAGRAM", 300)
    assert res.status_code == 201
    assert res.json()["objetivo"] == "LEADS"  # hereda el objetivo del plan
    detalle = client.get(f"{BASE}/{plan['id']}", headers=auth).json()
    assert detalle["presupuesto_asignado"] == 600
    assert detalle["presupuesto_disponible"] == 0


def test_t3_canales_exceden_presupuesto_422(client, auth, plan):
    _canal(client, auth, plan["id"], "FACEBOOK", 400)
    res = _canal(client, auth, plan["id"], "INSTAGRAM", 250)
    assert res.status_code == 422
    assert res.json()["rule"] == "BUDGET_EXCEEDED"


def test_editar_canal_que_excede_422(client, auth, plan):
    ch = _canal(client, auth, plan["id"], "FACEBOOK", 400).json()
    _canal(client, auth, plan["id"], "INSTAGRAM", 200)
    res = client.put(
        f"{BASE}/{plan['id']}/canales/{ch['id']}", json={"presupuesto_asignado": 450}, headers=auth
    )
    assert res.status_code == 422
    ok = client.put(
        f"{BASE}/{plan['id']}/canales/{ch['id']}", json={"presupuesto_asignado": 350}, headers=auth
    )
    assert ok.status_code == 200


def test_bajar_total_por_debajo_de_canales_422(client, auth, plan):
    _canal(client, auth, plan["id"], "FACEBOOK", 500)
    res = client.put(
        f"{BASE}/{plan['id']}", json={**PLAN_OK, "presupuesto_total": 400}, headers=auth
    )
    assert res.status_code == 422


def test_canal_repetido_409(client, auth, plan):
    _canal(client, auth, plan["id"], "FACEBOOK", 100)
    assert _canal(client, auth, plan["id"], "FACEBOOK", 100).status_code == 409


def test_borrar_canal_204(client, auth, plan):
    ch = _canal(client, auth, plan["id"], "INSTAGRAM", 100).json()
    assert client.delete(f"{BASE}/{plan['id']}/canales/{ch['id']}", headers=auth).status_code == 204
    assert client.get(f"{BASE}/{plan['id']}", headers=auth).json()["canales"] == []


# ---------- PUT / DELETE ----------


def test_actualizar_plan_200(client, auth, plan):
    res = client.put(
        f"{BASE}/{plan['id']}",
        json={**PLAN_OK, "nombre": "Navidad 2.0", "presupuesto_total": 800},
        headers=auth,
    )
    assert res.status_code == 200
    assert res.json()["nombre"] == "Navidad 2.0"
    assert res.json()["presupuesto_total"] == 800


def test_borrado_logico_204_y_luego_404(client, auth, plan):
    assert client.delete(f"{BASE}/{plan['id']}", headers=auth).status_code == 204
    assert client.get(f"{BASE}/{plan['id']}", headers=auth).status_code == 404
    assert client.get(BASE, headers=auth).json()["total"] == 0


# ---------- T2 / T6: optimización ----------


def test_t6_optimizar_sin_canales_422(client, auth, plan):
    res = client.post(f"{BASE}/{plan['id']}/optimizar-presupuesto", headers=auth)
    assert res.status_code == 422
    assert res.json()["rule"] == "NO_CHANNELS"


def test_t2_optimizar_aplica_distribucion_200(client, auth, plan, plan_repo):
    for tipo in ("FACEBOOK", "INSTAGRAM"):
        _canal(client, auth, plan["id"], tipo, 100)
    res = client.post(f"{BASE}/{plan['id']}/optimizar-presupuesto", headers=auth)
    assert res.status_code == 200
    body = res.json()
    assert body["plan"]["estado"] == "OPTIMIZADO"
    montos = {c["tipo_canal"]: c["presupuesto_asignado"] for c in body["plan"]["canales"]}
    assert round(sum(montos.values()), 2) == 600  # Σ == total exacto
    assert montos["INSTAGRAM"] == max(montos.values())  # rubro restaurante prioriza IG
    assert all(c["alcance_estimado"] for c in body["plan"]["canales"])
    assert body["optimizacion"]["algoritmo"] == "reglas_v1"
    assert "restaurante" in body["optimizacion"]["explicacion"]
    assert len(plan_repo.runs) == 1
    detalle = client.get(f"{BASE}/{plan['id']}", headers=auth).json()
    assert detalle["ultima_optimizacion"]["id"] == body["optimizacion"]["id"]


def test_optimizar_en_simulacion_no_modifica(client, auth, plan):
    _canal(client, auth, plan["id"], "FACEBOOK", 100)
    _canal(client, auth, plan["id"], "INSTAGRAM", 100)
    res = client.post(
        f"{BASE}/{plan['id']}/optimizar-presupuesto", json={"modo": "simulacion"}, headers=auth
    )
    assert res.status_code == 200
    assert res.json()["plan"]["estado"] == "BORRADOR"
    montos = [c["presupuesto_asignado"] for c in res.json()["plan"]["canales"]]
    assert montos == [100, 100]
    propuesta = [a["despues"] for a in res.json()["optimizacion"]["asignaciones"]]
    assert round(sum(propuesta), 2) == 600


def test_editar_canal_tras_optimizar_vuelve_a_borrador(client, auth, plan):
    ch = _canal(client, auth, plan["id"], "FACEBOOK", 100).json()
    client.post(f"{BASE}/{plan['id']}/optimizar-presupuesto", headers=auth)
    client.put(
        f"{BASE}/{plan['id']}/canales/{ch['id']}", json={"presupuesto_asignado": 50}, headers=auth
    )
    assert client.get(f"{BASE}/{plan['id']}", headers=auth).json()["estado"] == "BORRADOR"


def test_presupuesto_insuficiente_para_minimos_422(client, auth, org):
    plan = client.post(BASE, json={**PLAN_OK, "presupuesto_total": 50}, headers=auth).json()
    _canal(client, auth, plan["id"], "FACEBOOK", 10)
    res = client.post(f"{BASE}/{plan['id']}/optimizar-presupuesto", headers=auth)
    assert res.status_code == 422
    assert res.json()["rule"] == "INSUFFICIENT_BUDGET"


def test_ya_no_se_puede_crear_canal_whatsapp(client, auth, plan):
    r = _canal(client, auth, plan["id"], "WHATSAPP", 100)
    assert r.status_code in (400, 422)
