import time
from collections.abc import Callable, Iterator
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import TokenVerifier, get_token_verifier
from app.main import create_app

TEST_SUPABASE_URL = "https://test-project.supabase.co"


class StaticKeyVerifier(TokenVerifier):
    """Igual que TokenVerifier pero con una clave pública fija en vez de JWKS remoto."""

    def __init__(self, settings: Settings, public_key: Any) -> None:
        self._settings = settings
        self._public_key = public_key

    def _signing_key(self, token: str, alg: str) -> Any:
        if alg != "ES256":
            return super()._signing_key(token, alg)
        return self._public_key


@pytest.fixture(scope="session")
def ec_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def settings() -> Settings:
    return Settings(app_env="test", supabase_url=TEST_SUPABASE_URL, database_url="")


@pytest.fixture
def make_token(ec_key, settings) -> Callable[..., str]:
    def _make(**overrides: Any) -> str:
        now = int(time.time())
        claims = {
            "sub": "11111111-1111-1111-1111-111111111111",
            "email": "demo@adaptads.test",
            "role": "authenticated",
            "aud": "authenticated",
            "iss": settings.supabase_issuer,
            "iat": now,
            "exp": now + 3600,
        }
        claims.update(overrides)
        return jwt.encode(claims, ec_key, algorithm="ES256", headers={"kid": "test"})

    return _make


@pytest.fixture
def app(settings, ec_key):
    application = create_app()
    verifier = StaticKeyVerifier(settings, ec_key.public_key())
    application.dependency_overrides[get_token_verifier] = lambda: verifier
    return application


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c
