import time


def test_me_sin_token_401(client):
    res = client.get("/api/v1/me")
    assert res.status_code == 401
    assert res.json()["error"] == "UNAUTHORIZED"
    assert res.headers["www-authenticate"] == "Bearer"


def test_me_token_valido(client, make_token):
    res = client.get("/api/v1/me", headers={"Authorization": f"Bearer {make_token()}"})
    assert res.status_code == 200
    body = res.json()
    assert body["id"] == "11111111-1111-1111-1111-111111111111"
    assert body["email"] == "demo@adaptads.test"


def test_me_token_expirado_401(client, make_token):
    token = make_token(exp=int(time.time()) - 10)
    res = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


def test_me_audiencia_incorrecta_401(client, make_token):
    token = make_token(aud="anon")
    res = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


def test_me_emisor_incorrecto_401(client, make_token):
    token = make_token(iss="https://otro.supabase.co/auth/v1")
    res = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


def test_me_token_basura_401(client):
    res = client.get("/api/v1/me", headers={"Authorization": "Bearer no-es-un-jwt"})
    assert res.status_code == 401


def test_hs256_rechazado_sin_secreto(client, make_token):
    import jwt

    claims = jwt.decode(make_token(), options={"verify_signature": False})
    token = jwt.encode(claims, "secreto-cualquiera-de-32-bytes-min!!", algorithm="HS256")
    res = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401
