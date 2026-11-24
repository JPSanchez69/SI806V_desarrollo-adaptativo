"""Publicación de archivos en Cloudflare R2 (API compatible con S3, firma SigV4).

Sin dependencias extra: un PUT firmado con hmac/hashlib. El bucket es privado; el Worker
de Cloudflare lo sirve en *.workers.dev.
"""

import hashlib
import hmac
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import quote

import httpx
from fastapi import Depends

from app.core.config import Settings, get_settings


class StorageError(Exception):
    pass


class LandingPublisherPort(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...


def _h(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def sign_put(
    *,
    host: str,
    path: str,
    payload: bytes,
    content_type: str,
    access_key: str,
    secret_key: str,
    now: datetime,
    region: str = "auto",
) -> dict[str, str]:
    """Cabeceras firmadas (AWS SigV4) para un PUT de objeto."""
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    day = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()
    headers = {
        "content-type": content_type,
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    signed = ";".join(sorted(headers))
    canonical = "\n".join(
        [
            "PUT",
            quote(path, safe="/-_.~"),
            "",
            "".join(f"{k}:{headers[k]}\n" for k in sorted(headers)),
            signed,
            payload_hash,
        ]
    )
    scope = f"{day}/{region}/s3/aws4_request"
    to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()]
    )
    k = _h(_h(_h(_h(f"AWS4{secret_key}".encode(), day), region), "s3"), "aws4_request")
    signature = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        **{k: v for k, v in headers.items() if k != "host"},
        "authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
            f"SignedHeaders={signed}, Signature={signature}"
        ),
    }


class R2Publisher:
    def __init__(
        self,
        account_id: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._host = f"{account_id}.r2.cloudflarestorage.com"
        self._bucket = bucket
        self._ak = access_key
        self._sk = secret_key
        self._http = http

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        path = f"/{self._bucket}/{key}"
        headers = sign_put(
            host=self._host,
            path=path,
            payload=data,
            content_type=content_type,
            access_key=self._ak,
            secret_key=self._sk,
            now=datetime.now(UTC),
        )
        client = self._http or httpx.AsyncClient(timeout=30)
        try:
            res = await client.put(
                f"https://{self._host}{quote(path, safe='/-_.~')}", content=data, headers=headers
            )
        except httpx.HTTPError as exc:
            raise StorageError(f"No se pudo publicar en R2: {exc}") from exc
        finally:
            if self._http is None:
                await client.aclose()
        if res.status_code >= 300:
            raise StorageError(f"R2 respondió {res.status_code}: {res.text[:200]}")


def get_landing_publisher(
    settings: Settings = Depends(get_settings),
) -> LandingPublisherPort | None:
    if not settings.landings_configured:
        return None
    return R2Publisher(
        settings.cf_account_id,
        settings.r2_bucket,
        settings.r2_access_key_id,
        settings.r2_secret_access_key,
    )
