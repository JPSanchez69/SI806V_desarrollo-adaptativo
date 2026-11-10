def test_crear_organizacion_y_aparece_en_me(client, auth, org):
    assert org["rol"] == "OWNER"
    assert org["moneda"] == "PEN"
    me = client.get("/api/v1/me", headers=auth).json()
    assert [o["id"] for o in me["organizaciones"]] == [org["id"]]


def test_industria_desconocida_400(client, auth):
    res = client.post(
        "/api/v1/organizaciones", json={"nombre": "X", "industria": "minería"}, headers=auth
    )
    assert res.status_code == 400


def test_industrias_requiere_auth(client, auth):
    assert client.get("/api/v1/industrias").status_code == 401
    assert len(client.get("/api/v1/industrias", headers=auth).json()) >= 2


def test_sin_organizacion_403(client, auth):
    res = client.get("/api/v1/planes", headers=auth)
    assert res.status_code == 403
    assert res.json()["reason"] == "NO_ORGANIZATION"


def test_varias_organizaciones_exigen_cabecera(client, auth, org):
    client.post("/api/v1/organizaciones", json={"nombre": "Segunda"}, headers=auth)
    assert client.get("/api/v1/planes", headers=auth).status_code == 400
    res = client.get("/api/v1/planes", headers={**auth, "X-Organization-Id": org["id"]})
    assert res.status_code == 200


def test_cabecera_de_org_ajena_403(client, auth, auth_b, org):
    res = client.get("/api/v1/planes", headers={**auth_b, "X-Organization-Id": org["id"]})
    assert res.status_code == 403


def test_editar_organizacion(client, auth, org):
    res = client.put(
        f"/api/v1/organizaciones/{org['id']}",
        json={"nombre": "Don Pepe SAC", "industria": "generica", "whatsapp": "+51987654321"},
        headers=auth,
    )
    assert res.status_code == 200, res.text
    assert res.json()["nombre"] == "Don Pepe SAC"
    assert client.get("/api/v1/me", headers=auth).json()["organizaciones"][0]["industria"] == (
        "generica"
    )


def test_editar_organizacion_ajena_404(client, auth_b, org):
    res = client.put(f"/api/v1/organizaciones/{org['id']}", json={"nombre": "X"}, headers=auth_b)
    assert res.status_code == 404
