def test_health_ok(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_openapi_disponible(client):
    res = client.get("/openapi.json")
    assert res.status_code == 200
    assert "/api/v1/me" in res.json()["paths"]
