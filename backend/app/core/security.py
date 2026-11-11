"""Verificación del JWT emitido por Supabase Auth.

Proyectos nuevos de Supabase firman con claves asimétricas (ES256/RS256) publicadas en JWKS.
Si el proyecto aún usa la clave legacy HS256, se configura SUPABASE_JWT_SECRET.
"""

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.errors import ServiceUnavailableError, UnauthorizedError

_ASYMMETRIC_ALGS = ["ES256", "RS256", "EdDSA"]


@dataclass(frozen=True)
class CurrentUser:
    id: str
    email: str | None
    role: str
    claims: dict[str, Any]


class TokenVerifier:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        # timeout explícito: en un arranque en frío no debe colgar el request.
        self._jwks = jwt.PyJWKClient(
            settings.supabase_jwks_url, cache_keys=True, lifespan=3600, timeout=5
        )

    def warm_up(self) -> int:
        """Descarga y cachea las claves JWKS (se llama al arrancar el contenedor)."""
        return len(self._jwks.get_signing_keys())

    def _signing_key(self, token: str, alg: str) -> Any:
        if alg == "HS256":
            if not self._settings.supabase_jwt_secret:
                raise UnauthorizedError("HS256 no habilitado")
            return self._settings.supabase_jwt_secret
        if alg not in _ASYMMETRIC_ALGS:
            raise UnauthorizedError("Algoritmo no permitido")
        return self._jwks.get_signing_key_from_jwt(token).key

    def verify(self, token: str) -> dict[str, Any]:
        try:
            alg = jwt.get_unverified_header(token).get("alg", "")
            return jwt.decode(
                token,
                self._signing_key(token, alg),
                algorithms=[alg],
                audience=self._settings.supabase_jwt_audience,
                issuer=self._settings.supabase_issuer,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
        except UnauthorizedError:
            raise
        except jwt.PyJWKClientConnectionError as exc:
            # No es culpa del token: no se pudo descargar la JWKS (red/arranque en frío).
            raise ServiceUnavailableError("No se pudo validar la sesión, reintenta") from exc
        except (jwt.PyJWTError, jwt.PyJWKClientError) as exc:
            raise UnauthorizedError("Token inválido") from exc


@lru_cache
def _cached_verifier() -> TokenVerifier:
    return TokenVerifier(get_settings())


def get_token_verifier() -> TokenVerifier:
    """Dependencia sobrescribible en pruebas (app.dependency_overrides)."""
    return _cached_verifier()


_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    verifier: TokenVerifier = Depends(get_token_verifier),
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Falta el token Bearer")
    claims = verifier.verify(credentials.credentials)
    return CurrentUser(
        id=claims["sub"],
        email=claims.get("email"),
        role=claims.get("role", "authenticated"),
        claims=claims,
    )
