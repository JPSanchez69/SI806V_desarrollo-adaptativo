"""Límites de uso en memoria (por instancia). Con max-instances=2 el tope global queda acotado
(≤ 2× el límite) sin depender de Redis; suficiente para el alcance del curso."""

import base64
import json
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_s: float = 60.0) -> None:
        self.limit = limit
        self.window = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> float | None:
        """Registra un intento. Devuelve None si se permite o los segundos a esperar."""
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return max(1.0, self.window - (now - q[0]))
        q.append(now)
        return None


def _client_key(request: Request) -> str:
    """Usuario (sub del JWT, sin verificar: solo para contar) o IP del cliente."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer ") and auth.count(".") == 2:
        try:
            payload = auth.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            sub = json.loads(base64.urlsafe_b64decode(payload)).get("sub")
            if sub:
                return f"u:{sub}"
        except ValueError:
            pass
    fwd = request.headers.get("x-forwarded-for", "")
    return f"ip:{fwd.split(',')[0].strip() or (request.client.host if request.client else '?')}"


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limiter: SlidingWindowLimiter, exempt: tuple[str, ...] = ()) -> None:
        super().__init__(app)
        self._limiter = limiter
        self._exempt = exempt

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path.startswith(self._exempt):
            return await call_next(request)
        wait = self._limiter.check(_client_key(request))
        if wait is not None:
            return JSONResponse(
                {"error": "RATE_LIMITED", "message": "Demasiadas solicitudes; espera un momento"},
                status_code=429,
                headers={"Retry-After": str(int(wait))},
            )
        return await call_next(request)
