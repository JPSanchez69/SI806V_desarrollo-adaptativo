"""Errores de aplicación y su traducción a HTTP (contrato en docs/03-contrato-apis.md).

- 400 VALIDATION_ERROR  → forma del request inválida (Pydantic) o regla de formato.
- 401 UNAUTHORIZED      → token ausente o inválido.
- 403 FORBIDDEN         → sin acceso a la organización.
- 404 NOT_FOUND         → recurso inexistente (o de otra organización).
- 409 INVALID_STATE     → transición de estado no permitida.
- 422 BUSINESS_RULE     → regla de negocio violada (p.ej. presupuesto excedido).
- 502 UPSTREAM_ERROR    → falla de un proveedor externo (Meta, LLM, R2).
"""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("adaptads.errors")


class AppError(Exception):
    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "INTERNAL_ERROR"

    def __init__(self, message: str = "", **extra: Any) -> None:
        super().__init__(message or self.code)
        self.message = message
        self.extra = extra

    def to_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {"error": self.code}
        if self.message:
            body["message"] = self.message
        body.update(self.extra)
        return body


class ValidationAppError(AppError):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "VALIDATION_ERROR"


class UnauthorizedError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "UNAUTHORIZED"


class ForbiddenError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "FORBIDDEN"


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "NOT_FOUND"


class InvalidStateError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "INVALID_STATE"


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "CONFLICT"


class BusinessRuleError(AppError):
    status_code = 422  # constante renombrada entre versiones de Starlette
    code = "BUSINESS_RULE"

    def __init__(self, rule: str, message: str = "") -> None:
        super().__init__(message, rule=rule)


class RateLimitError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "RATE_LIMITED"


class ServiceUnavailableError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "SERVICE_UNAVAILABLE"


class UpstreamError(AppError):
    status_code = status.HTTP_502_BAD_GATEWAY
    code = "UPSTREAM_ERROR"

    def __init__(self, provider: str, message: str = "") -> None:
        super().__init__(message, provider=provider)


_HTTP_CODES = {
    400: "VALIDATION_ERROR",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
}


def _format_validation_errors(exc: RequestValidationError) -> list[dict[str, str]]:
    details = []
    for err in exc.errors():
        loc = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")]
        details.append({"field": ".".join(loc) or "body", "msg": err.get("msg", "")})
    return details


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if isinstance(exc, UnauthorizedError) else None
        return JSONResponse(exc.to_body(), status_code=exc.status_code, headers=headers)

    # FastAPI devuelve 422 por defecto; el documento base exige 400 para datos mal formados.
    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"error": "VALIDATION_ERROR", "details": _format_validation_errors(exc)},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    # Fallas de infraestructura (BD o red caída/lenta): 503 explícito, reintentable por el cliente.
    async def _unavailable(_: Request, exc: Exception) -> JSONResponse:
        log.warning("servicio no disponible: %s: %s", type(exc).__name__, exc)
        return JSONResponse(
            {"error": "SERVICE_UNAVAILABLE", "message": "Servicio temporalmente no disponible"},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Retry-After": "2"},
        )

    for exc_type in (OperationalError, InterfaceError, TimeoutError, ConnectionError):
        app.add_exception_handler(exc_type, _unavailable)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse({"error": code}, status_code=exc.status_code)
