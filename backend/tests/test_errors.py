"""Contrato de errores (docs/03-contrato-apis.md) con un router de prueba."""

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.errors import BusinessRuleError, InvalidStateError, NotFoundError


class Payload(BaseModel):
    nombre: str = Field(min_length=1)
    presupuesto_total: float = Field(gt=0)


@pytest.fixture
def err_client(app):
    router = APIRouter()

    @router.post("/_t/validar")
    async def validar(p: Payload) -> dict:
        return p.model_dump()

    @router.get("/_t/404")
    async def no_existe() -> dict:
        raise NotFoundError()

    @router.get("/_t/422")
    async def regla() -> dict:
        raise BusinessRuleError("BUDGET_EXCEEDED", "La suma de canales supera el total")

    @router.get("/_t/409")
    async def estado() -> dict:
        raise InvalidStateError()

    app.include_router(router)
    with TestClient(app) as c:
        yield c


def test_payload_mal_formado_devuelve_400(err_client):
    res = err_client.post("/_t/validar", json={"nombre": "", "presupuesto_total": "abc"})
    assert res.status_code == 400
    body = res.json()
    assert body["error"] == "VALIDATION_ERROR"
    assert {d["field"] for d in body["details"]} == {"nombre", "presupuesto_total"}


def test_presupuesto_negativo_devuelve_400(err_client):
    res = err_client.post("/_t/validar", json={"nombre": "x", "presupuesto_total": -5})
    assert res.status_code == 400


def test_json_invalido_devuelve_400(err_client):
    res = err_client.post(
        "/_t/validar", content="{no json", headers={"Content-Type": "application/json"}
    )
    assert res.status_code == 400


def test_not_found_404(err_client):
    res = err_client.get("/_t/404")
    assert res.status_code == 404
    assert res.json() == {"error": "NOT_FOUND"}


def test_regla_negocio_422(err_client):
    res = err_client.get("/_t/422")
    assert res.status_code == 422
    assert res.json()["rule"] == "BUDGET_EXCEEDED"


def test_estado_invalido_409(err_client):
    assert err_client.get("/_t/409").status_code == 409


def test_ruta_inexistente_404(client):
    res = client.get("/no-existe")
    assert res.status_code == 404
    assert res.json() == {"error": "NOT_FOUND"}


def test_falla_de_infraestructura_devuelve_503(app):
    from sqlalchemy.exc import OperationalError

    router = APIRouter()

    @router.get("/_t/db-caida")
    async def db_caida() -> dict:
        raise OperationalError("select 1", {}, ConnectionRefusedError("pooler"))

    @router.get("/_t/timeout")
    async def lento() -> dict:
        raise TimeoutError()

    app.include_router(router)
    with TestClient(app, raise_server_exceptions=False) as c:
        for path in ("/_t/db-caida", "/_t/timeout"):
            res = c.get(path)
            assert res.status_code == 503
            assert res.json()["error"] == "SERVICE_UNAVAILABLE"
            assert res.headers["retry-after"] == "2"


def test_error_whatsapp_personal_explica_que_hacer():
    from app.modules.meta.graph import MetaApiError

    e = MetaApiError("Invalid parameter", code=100, subcode=2446885, user_msg="texto técnico")
    assert "WhatsApp Business" in e.describe()
    assert "texto técnico" not in e.describe()


def test_paginas_legales_publicas(client):
    for path in ("/privacidad", "/eliminacion-de-datos"):
        r = client.get(path)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/html")
        assert "AdaptAds" in r.text
