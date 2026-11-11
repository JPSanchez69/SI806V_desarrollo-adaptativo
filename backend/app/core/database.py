"""Conexión async a Postgres (Supabase) vía Supavisor en modo transaction (puerto 6543).

En modo transaction no se pueden reutilizar prepared statements entre conexiones,
por eso statement_cache_size=0 y NullPool (Cloud Run escala instancias; el pool lo hace Supavisor).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from uuid import uuid4

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.errors import BusinessRuleError, ConflictError, ValidationAppError


@lru_cache
def get_engine() -> AsyncEngine:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL no configurada")
    return create_async_engine(
        url,
        poolclass=NullPool,
        connect_args={
            "statement_cache_size": 0,
            # Una conexión colgada termina en error (→ 503) y no en un request silencioso.
            "timeout": 10,
            "command_timeout": 30,
            "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__",
        },
    )


@lru_cache
def _session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with _session_factory()() as session:
        yield session


def _sqlstate(exc: DBAPIError) -> str | None:
    orig = exc.orig
    for candidate in (orig, getattr(orig, "__cause__", None)):
        code = getattr(candidate, "sqlstate", None) or getattr(candidate, "pgcode", None)
        if code:
            return str(code)
    return None


@asynccontextmanager
async def translate_db_errors() -> AsyncIterator[None]:
    """Traduce errores de Postgres a errores de aplicación (contrato HTTP)."""
    try:
        yield
    except DBAPIError as exc:
        code = _sqlstate(exc)
        if code == "P0422":  # trigger private.check_plan_budget
            raise BusinessRuleError(
                "BUDGET_EXCEEDED", "La suma de canales supera el presupuesto total"
            ) from exc
        if code == "23505":
            raise ConflictError("El recurso ya existe") from exc
        if code in ("23514", "23502", "22P02", "22003"):
            raise ValidationAppError("Datos rechazados por la base de datos") from exc
        raise
