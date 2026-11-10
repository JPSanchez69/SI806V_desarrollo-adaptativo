from functools import lru_cache
from typing import Annotated, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración leída de variables de entorno (o de backend/.env en local)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    app_name: str = "AdaptAds API"
    api_prefix: str = "/api/v1"

    supabase_url: str = ""
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_secret: str = ""  # solo para proyectos con clave JWT legacy (HS256)

    database_url: str = ""

    cors_origins: Annotated[list[str], NoDecode] = []

    # Rol del proceso: "api" (público), "worker" (rutas /internal, privado) o "all" (local).
    app_role: Literal["api", "worker", "all"] = "api"

    # Cloud Tasks (outbox → worker). Si falta algo, los eventos quedan PENDING y
    # los recoge el barrido del Scheduler (/internal/cron/dispatch-pending).
    gcp_project: str = ""
    gcp_region: str = "southamerica-east1"
    tasks_queue: str = "adaptads-events"
    worker_url: str = ""
    tasks_invoker_sa: str = ""

    # Meta Marketing API (cuenta del equipo; por organización en una versión futura).
    meta_api_version: str = "v27.0"
    meta_access_token: str = ""
    meta_app_secret: str = ""
    meta_ad_account_id: str = ""
    meta_page_id: str = ""
    meta_country: str = "PE"
    meta_validate_only: bool = False  # true: Meta valida pero no crea nada

    @property
    def meta_configured(self) -> bool:
        """La API solo necesita saber a qué cuenta/página apunta; el token vive en el worker."""
        return bool(self.meta_ad_account_id and self.meta_page_id)

    @property
    def tasks_configured(self) -> bool:
        return bool(self.gcp_project and self.worker_url and self.tasks_invoker_sa)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @property
    def supabase_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_issuer}/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
