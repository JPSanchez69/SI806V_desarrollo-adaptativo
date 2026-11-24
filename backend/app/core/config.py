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
    # Correo de contacto que muestran /privacidad y /eliminacion-de-datos (lo define el equipo).
    legal_contact_email: str = ""
    meta_validate_only: bool = False  # true: Meta valida pero no crea nada

    # IA generativa: Gemini en Vertex AI (ADR-009). Los modelos vigentes solo están
    # disponibles para proyectos nuevos en el endpoint "global" (verificado 2026-11-11).
    vertex_location: str = "global"
    vertex_model: str = "gemini-3.5-flash-lite"
    # Precio por 1M tokens (USD), pago por uso. Verificar en la página de precios de Vertex AI.
    ai_price_input_per_mtok: float = 0.30
    ai_price_output_per_mtok: float = 2.50
    ai_thinking_level: str = "low"  # menos razonamiento interno = menos tokens de salida
    usd_to_pen: float = 3.75
    # Agente con herramientas de Meta + autocrítica: ~35 s medidos con Gemini real.
    ai_timeout_s: float = 60.0
    ai_max_concurrency: int = 4  # llamadas simultáneas al LLM por instancia
    ai_rate_per_minute: int = 10  # propuestas por usuario por minuto
    api_rate_per_minute: int = 120  # requests por usuario/IP por minuto (toda la API)
    gcp_access_token: str = ""  # solo local; en Cloud Run se usa el metadata server

    # Landings (ADR-005 Plan C): HTML estático en Cloudflare R2, servido por un Worker en
    # *.workers.dev. El formulario de contactos llega a la API pública (public_api_url).
    cf_account_id: str = ""
    r2_bucket: str = "adaptads-landings"
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    landing_base_url: str = ""  # https://adaptads-landings.<subdominio>.workers.dev
    public_api_url: str = ""  # URL pública de esta API (acción del formulario)
    turnstile_site_key: str = ""
    turnstile_secret_key: str = ""
    lead_rate_per_minute: int = 5  # envíos del formulario por IP y landing

    # Imágenes generadas con IA: solo si el crédito de GCP cubre Vertex (docs/09, parte B).
    ai_images_enabled: bool = False
    ai_image_model: str = "gemini-3.1-flash-lite-image"
    ai_image_price_usd: float = 0.034  # por imagen 1K (Vertex, endpoint global)
    ai_images_budget_usd: float = 5.0  # tope global; al llegar se pide una foto
    ai_images_per_plan: int = 3

    @property
    def ai_configured(self) -> bool:
        return bool(self.gcp_project and self.vertex_model)

    @property
    def meta_configured(self) -> bool:
        """La API solo necesita saber a qué cuenta/página apunta; el token vive en el worker."""
        return bool(self.meta_ad_account_id and self.meta_page_id)

    @property
    def landings_configured(self) -> bool:
        return bool(
            self.cf_account_id
            and self.r2_access_key_id
            and self.r2_secret_access_key
            and self.landing_base_url
        )

    @field_validator(
        "r2_access_key_id",
        "r2_secret_access_key",
        "turnstile_secret_key",
        "meta_access_token",
        mode="before",
    )
    @classmethod
    def _strip_secret(cls, value: object) -> object:
        # Secret Manager puede traer saltos de línea si se guardó desde PowerShell.
        return value.strip() if isinstance(value, str) else value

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
