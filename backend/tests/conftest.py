import time
from collections.abc import Callable, Iterator
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import TokenVerifier, get_token_verifier
from app.main import create_app
from app.modules.adaptive.router import get_adaptive_repository
from app.modules.agent.deps import get_agent_repository
from app.modules.ai.router import get_ai_repository, get_llm
from app.modules.creatives.router import (
    get_creative_repository,
    get_image_gen,
    get_meta_images,
)
from app.modules.landings.router import get_landing_repository, get_turnstile
from app.modules.landings.storage import get_landing_publisher
from app.modules.meta.router import (
    get_event_dispatcher,
    get_event_repository,
    get_meta_campaign_repository,
    get_meta_reader,
)
from app.modules.organizations.deps import get_org_repository
from app.modules.plans.router import get_plan_repository
from tests.fakes import (
    FakeAdaptiveRepository,
    FakeAgentRepository,
    FakeAiRepository,
    FakeCreativeRepository,
    FakeDispatcher,
    FakeEventRepository,
    FakeImageGen,
    FakeLandingRepository,
    FakeLlm,
    FakeMetaCampaignRepository,
    FakeMetaImages,
    FakeMetaReader,
    FakeOrganizationRepository,
    FakePlanRepository,
    FakePublisher,
    FakeTurnstile,
)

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
    return Settings(
        app_env="test",
        app_role="all",
        supabase_url=TEST_SUPABASE_URL,
        database_url="",
        meta_access_token="test-token",  # noqa: S106
        meta_ad_account_id="act_123",
        meta_page_id="999",
        cf_account_id="cf123",
        r2_access_key_id="ak",
        r2_secret_access_key="sk",  # noqa: S106
        landing_base_url="https://adaptads-landings.adaptads.workers.dev",
        public_api_url="https://api.test",
        turnstile_site_key="0xSITE",
        turnstile_secret_key="ts",  # noqa: S106
    )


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
def org_repo() -> FakeOrganizationRepository:
    return FakeOrganizationRepository()


@pytest.fixture
def plan_repo() -> FakePlanRepository:
    return FakePlanRepository()


@pytest.fixture
def meta_reader() -> "FakeMetaReader":
    return FakeMetaReader()


@pytest.fixture
def image_gen() -> FakeImageGen:
    return FakeImageGen()


@pytest.fixture
def landing_repo() -> FakeLandingRepository:
    return FakeLandingRepository()


@pytest.fixture
def publisher() -> FakePublisher:
    return FakePublisher()


@pytest.fixture
def turnstile() -> FakeTurnstile:
    return FakeTurnstile()


@pytest.fixture
def adaptive_repo() -> FakeAdaptiveRepository:
    return FakeAdaptiveRepository()


@pytest.fixture
def meta_repo() -> FakeMetaCampaignRepository:
    return FakeMetaCampaignRepository()


@pytest.fixture
def event_repo() -> FakeEventRepository:
    return FakeEventRepository()


@pytest.fixture
def dispatcher() -> FakeDispatcher:
    return FakeDispatcher()


@pytest.fixture
def ai_repo() -> FakeAiRepository:
    return FakeAiRepository()


@pytest.fixture
def llm() -> FakeLlm:
    return FakeLlm()


@pytest.fixture
def agent_repo() -> FakeAgentRepository:
    return FakeAgentRepository()


@pytest.fixture
def creative_repo() -> FakeCreativeRepository:
    return FakeCreativeRepository()


@pytest.fixture
def meta_images() -> FakeMetaImages:
    return FakeMetaImages()


@pytest.fixture
def app(
    settings,
    ec_key,
    org_repo,
    plan_repo,
    event_repo,
    dispatcher,
    ai_repo,
    llm,
    agent_repo,
    creative_repo,
    meta_images,
    meta_repo,
    adaptive_repo,
    landing_repo,
    publisher,
    turnstile,
    image_gen,
    meta_reader,
):
    application = create_app(settings)
    verifier = StaticKeyVerifier(settings, ec_key.public_key())
    application.dependency_overrides[get_settings] = lambda: settings
    application.dependency_overrides[get_token_verifier] = lambda: verifier
    application.dependency_overrides[get_org_repository] = lambda: org_repo
    application.dependency_overrides[get_plan_repository] = lambda: plan_repo
    application.dependency_overrides[get_event_repository] = lambda: event_repo
    application.dependency_overrides[get_event_dispatcher] = lambda: dispatcher
    application.dependency_overrides[get_ai_repository] = lambda: ai_repo
    application.dependency_overrides[get_llm] = lambda: llm
    application.dependency_overrides[get_agent_repository] = lambda: agent_repo
    application.dependency_overrides[get_creative_repository] = lambda: creative_repo
    application.dependency_overrides[get_meta_images] = lambda: meta_images
    application.dependency_overrides[get_meta_campaign_repository] = lambda: meta_repo
    application.dependency_overrides[get_adaptive_repository] = lambda: adaptive_repo
    application.dependency_overrides[get_landing_repository] = lambda: landing_repo
    application.dependency_overrides[get_landing_publisher] = lambda: publisher
    application.dependency_overrides[get_turnstile] = lambda: turnstile
    application.dependency_overrides[get_meta_reader] = lambda: meta_reader
    application.dependency_overrides[get_image_gen] = lambda: image_gen
    return application


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


USER_A = "11111111-1111-1111-1111-111111111111"
USER_B = "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def auth(make_token) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(sub=USER_A)}"}


@pytest.fixture
def auth_b(make_token) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(sub=USER_B, email='b@adaptads.test')}"}


@pytest.fixture
def org(client, auth) -> dict[str, Any]:
    res = client.post(
        "/api/v1/organizaciones",
        json={"nombre": "Pollería Don Pepe", "industria": "restaurante"},
        headers=auth,
    )
    assert res.status_code == 201, res.text
    return res.json()


PLAN_OK = {
    "nombre": "Campaña Navidad",
    "objetivo": "LEADS",
    "presupuesto_total": 600,
    "fecha_inicio": "2026-12-01",
    "fecha_fin": "2026-12-24",
    "descripcion_negocio": "Pollería familiar con delivery",
}


@pytest.fixture
def plan(client, auth, org) -> dict[str, Any]:
    res = client.post("/api/v1/planes", json=PLAN_OK, headers=auth)
    assert res.status_code == 201, res.text
    return res.json()
