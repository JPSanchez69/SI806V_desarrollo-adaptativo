"""Token de acceso a APIs de Google sin SDK: metadata server en Cloud Run, o un token
explícito en local (GCP_ACCESS_TOKEN=$(gcloud auth print-access-token))."""

import time

import httpx

from app.core.config import Settings

# URL del metadata server de Cloud Run (no es un secreto).
_METADATA = "http://metadata.google.internal/computeMetadata/v1"
_TOKEN_URL = f"{_METADATA}/instance/service-accounts/default/token"

_cache: dict[str, float | str] = {}


async def access_token(settings: Settings, client: httpx.AsyncClient) -> str:
    if settings.gcp_access_token:
        return settings.gcp_access_token
    if _cache and float(_cache["exp"]) > time.time() + 60:
        return str(_cache["token"])
    res = await client.get(_TOKEN_URL, headers={"Metadata-Flavor": "Google"}, timeout=5)
    res.raise_for_status()
    data = res.json()
    _cache.update(token=data["access_token"], exp=time.time() + int(data.get("expires_in", 300)))
    return data["access_token"]
