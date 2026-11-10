from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.modules.health.router import router as health_router
from app.modules.me.router import router as me_router
from app.modules.meta.router import router as meta_router
from app.modules.organizations.router import router as organizations_router
from app.modules.plans.router import router as plans_router
from app.modules.worker.router import router as worker_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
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

    register_error_handlers(app)

    app.include_router(health_router)
    if settings.app_role in ("api", "all"):
        app.include_router(me_router, prefix=settings.api_prefix)
        app.include_router(organizations_router, prefix=settings.api_prefix)
        app.include_router(plans_router, prefix=settings.api_prefix)
        app.include_router(meta_router, prefix=settings.api_prefix)
    if settings.app_role in ("worker", "all"):
        app.include_router(worker_router)
    return app


app = create_app()
