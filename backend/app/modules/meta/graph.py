"""Adaptador HTTP de la Meta Graph / Marketing API (puerto MetaAdsPort)."""

import json
from typing import Any, Protocol

import httpx

GRAPH_URL = "https://graph.facebook.com"


class MetaApiError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        code: int | None = None,
        subcode: int | None = None,
        user_msg: str | None = None,
        transient: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.subcode = subcode
        self.user_msg = user_msg
        self.transient = transient

    def describe(self) -> str:
        detail = self.user_msg or str(self)
        return f"Meta {self.code}/{self.subcode}: {detail}"


class MetaAdsPort(Protocol):
    async def create_campaign(self, ad_account: str, params: dict[str, Any]) -> str | None: ...
    async def create_adset(self, ad_account: str, params: dict[str, Any]) -> str | None: ...


def _encode(params: dict[str, Any]) -> dict[str, str]:
    """Graph API recibe form-data; listas/dicts van como JSON."""
    out: dict[str, str] = {}
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, (dict, list)):
            out[k] = json.dumps(v, separators=(",", ":"))
        elif isinstance(v, bool):
            out[k] = "true" if v else "false"
        else:
            out[k] = str(v)
    return out


class MetaGraphClient:
    def __init__(
        self,
        access_token: str,
        api_version: str,
        *,
        validate_only: bool = False,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._token = access_token
        self._version = api_version
        self._validate_only = validate_only
        self._http = http

    async def _post(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        data = _encode(params)
        if self._validate_only:
            data["execution_options"] = '["validate_only"]'
        client = self._http or httpx.AsyncClient(timeout=30)
        try:
            res = await client.post(
                f"{GRAPH_URL}/{self._version}/{path}",
                data=data,
                headers={"Authorization": f"Bearer {self._token}"},
            )
        except httpx.HTTPError as exc:
            raise MetaApiError(f"Error de red con Meta: {exc}", transient=True) from exc
        finally:
            if self._http is None:
                await client.aclose()
        body = res.json() if res.content else {}
        if res.status_code >= 400 or "error" in body:
            err = body.get("error", {})
            raise MetaApiError(
                err.get("message", f"HTTP {res.status_code}"),
                status=res.status_code,
                code=err.get("code"),
                subcode=err.get("error_subcode"),
                user_msg=err.get("error_user_msg"),
                transient=bool(err.get("is_transient")) or res.status_code >= 500,
            )
        return body

    async def create_campaign(self, ad_account: str, params: dict[str, Any]) -> str | None:
        return (await self._post(f"{ad_account}/campaigns", params)).get("id")

    async def create_adset(self, ad_account: str, params: dict[str, Any]) -> str | None:
        return (await self._post(f"{ad_account}/adsets", params)).get("id")
