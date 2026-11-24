import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.security import get_token_verifier
from app.modules.adaptive.router import router as adaptive_router
from app.modules.agent.router import router as agent_router
from app.modules.ai.router import router as ai_router
from app.modules.creatives.router import router as creatives_router
from app.modules.health.router import router as health_router
from app.modules.landings.router import public_router as landings_public_router
from app.modules.landings.router import router as landings_router
from app.modules.legal.router import router as legal_router
from app.modules.me.router import router as me_router
from app.modules.meta.router import router as meta_router
from app.modules.organizations.router import router as organizations_router
from app.modules.plans.router import router as plans_router
from app.modules.worker.router import router as worker_router
from app.shared.ratelimit import RateLimitMiddleware, SlidingWindowLimiter

log = logging.getLogger("adaptads")


def _lifespan(settings: Settings):
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Arranque en frío: precarga la JWKS en segundo plano para que el primer request
        # autenticado no pague la descarga (no bloquea el arranque del contenedor).
        task = None
        if (
            settings.app_role in ("api", "all")
            and settings.supabase_url
            and settings.app_env != "test"
        ):

            async def _warm() -> None:
                try:
                    n = await asyncio.to_thread(get_token_verifier().warm_up)
                    log.info("JWKS precargada (%s claves)", n)
                except Exception:  # noqa: BLE001 — se reintentará en el primer request
                    log.warning("no se pudo precargar la JWKS", exc_info=True)

            task = asyncio.create_task(_warm())
        yield
        if task and not task.done():
            task.cancel()

    return lifespan


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        lifespan=_lifespan(settings),
        title=settings.app_name,
        version="0.3.0",
        description="API REST propia de AdaptAds: planes de marketing, optimización "
        "adaptativa de presupuesto, landings y campañas en Meta.",
    )

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    if settings.app_role == "api":
        # Protege la API pública de ráfagas (por usuario o IP). /health y /docs quedan libres.
        app.add_middleware(
            RateLimitMiddleware,
            limiter=SlidingWindowLimiter(settings.api_rate_per_minute, 60),
            exempt=("/health", "/docs", "/openapi.json"),
        )

    register_error_handlers(app)

    app.include_router(health_router)
    app.include_router(legal_router)  # /privacidad y /eliminacion-de-datos (públicas)
    if settings.app_role in ("api", "all"):
        app.include_router(me_router, prefix=settings.api_prefix)
        app.include_router(organizations_router, prefix=settings.api_prefix)
        app.include_router(adaptive_router, prefix=settings.api_prefix)  # antes: /planes/demo
        app.include_router(plans_router, prefix=settings.api_prefix)
        app.include_router(meta_router, prefix=settings.api_prefix)
        app.include_router(ai_router, prefix=settings.api_prefix)
        app.include_router(agent_router, prefix=settings.api_prefix)
        app.include_router(creatives_router, prefix=settings.api_prefix)
        app.include_router(landings_router, prefix=settings.api_prefix)
        app.include_router(landings_public_router, prefix=settings.api_prefix)
    if settings.app_role in ("worker", "all"):
        app.include_router(worker_router)
    return app


app = create_app()
