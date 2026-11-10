from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.modules.health.router import router as health_router
from app.modules.me.router import router as me_router
from app.modules.organizations.router import router as organizations_router
from app.modules.plans.router import router as plans_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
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
    app.include_router(me_router, prefix=settings.api_prefix)
    app.include_router(organizations_router, prefix=settings.api_prefix)
    app.include_router(plans_router, prefix=settings.api_prefix)
    return app


app = create_app()
