"""Adaptador HTTP de la Meta Graph / Marketing API (puerto MetaAdsPort)."""

import base64
import json
from datetime import date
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
        detail = AYUDA_META.get(self.subcode or 0) or self.user_msg or str(self)
        return f"Meta {self.code}/{self.subcode}: {detail}"


# Errores de Meta frecuentes → qué debe hacer el usuario (en lugar del texto técnico).
AYUDA_META: dict[int, str] = {
    2446885: (
        "El número de WhatsApp conectado a tu página de Facebook es una cuenta personal. "
        "Instala WhatsApp Business con ese número y conéctalo a la página (Configuración de la "
        "página → WhatsApp). Luego vuelve a lanzar: solo se crearán los anuncios que faltan."
    ),
    1885183: (
        "La app de Meta está en modo desarrollo. Publícala (Publicar → Go live) para poder "
        "crear anuncios."
    ),
    2446307: (
        "Meta exige un tope de gasto mínimo por campaña; el gasto sigue limitado por el "
        "presupuesto del conjunto de anuncios y su fecha de fin."
    ),
}


class MetaAdsPort(Protocol):
    async def create_campaign(self, ad_account: str, params: dict[str, Any]) -> str | None: ...
    async def create_adset(self, ad_account: str, params: dict[str, Any]) -> str | None: ...
    async def create_adcreative(self, ad_account: str, params: dict[str, Any]) -> str | None: ...
    async def create_ad(self, ad_account: str, params: dict[str, Any]) -> str | None: ...


class MetaStatusPort(Protocol):
    """Cambios de estado (activar/pausar) y tope de gasto de la campaña."""

    async def update_status(self, object_id: str, status: str) -> None: ...
    async def set_spend_cap(self, campaign_id: str, cap_minor: int) -> None: ...


class MetaInsightsPort(Protocol):
    """Lectura de métricas y ajustes que aplica el ciclo adaptativo."""

    async def insights(self, ad_id: str, since: date, until: date) -> list[dict[str, Any]]: ...
    async def update_status(self, object_id: str, status: str) -> None: ...
    async def update_adset_budget(
        self, adset_id: str, *, daily_minor: int | None = None, lifetime_minor: int | None = None
    ) -> None: ...


class MetaImagePort(Protocol):
    async def upload_image(self, ad_account: str, filename: str, data: bytes) -> dict[str, str]: ...


class MetaSearchPort(Protocol):
    """Lecturas de segmentación (sin efectos): las usa el agente al proponer."""

    async def search_geo(self, q: str, country: str) -> list[dict[str, Any]]: ...
    async def search_interests(self, q: str) -> list[dict[str, Any]]: ...
    async def delivery_estimate(
        self, ad_account: str, targeting: dict[str, Any], goal: str
    ) -> dict[str, Any] | None: ...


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

    async def _request(
        self, method: str, path: str, params: dict[str, Any], timeout: float = 30
    ) -> dict[str, Any]:
        data = _encode(params)
        client = self._http or httpx.AsyncClient(timeout=timeout)
        try:
            res = await client.request(
                method,
                f"{GRAPH_URL}/{self._version}/{path}",
                data=data if method == "POST" else None,
                params=data if method == "GET" else None,
                headers={"Authorization": f"Bearer {self._token}"},
            )
        except httpx.HTTPError as exc:
            raise MetaApiError(f"Error de red con Meta: {exc}", transient=True) from exc
        finally:
            if self._http is None:
                await client.aclose()
        return self._check(res)

    async def _post(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._validate_only:
            params = {**params, "execution_options": ["validate_only"]}
        return await self._request("POST", path, params)

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        return await self._request("GET", path, params, timeout=10)

    # ---- Lectura: segmentación y estimación (las usa el agente al proponer) ----

    async def search_geo(self, q: str, country: str) -> list[dict[str, Any]]:
        body = await self._get(
            "search",
            {
                "type": "adgeolocation",
                "q": q,
                "country_code": country,
                "location_types": ["city", "subcity", "neighborhood", "region"],
                "limit": 6,
            },
        )
        return [
            {
                "key": str(x.get("key")),
                "name": x.get("name"),
                "tipo": x.get("type"),
                "region": x.get("region"),
            }
            for x in body.get("data", [])
            if x.get("key")
        ]

    async def search_interests(self, q: str) -> list[dict[str, Any]]:
        body = await self._get(
            "search", {"type": "adinterest", "q": q, "locale": "es_LA", "limit": 6}
        )
        return [
            {
                "id": str(x.get("id")),
                "name": x.get("name"),
                "audiencia": x.get("audience_size_upper_bound") or x.get("audience_size"),
            }
            for x in body.get("data", [])
            if x.get("id")
        ]

    async def delivery_estimate(
        self, ad_account: str, targeting: dict[str, Any], goal: str
    ) -> dict[str, Any] | None:
        body = await self._get(
            f"{ad_account}/delivery_estimate",
            {"targeting_spec": targeting, "optimization_goal": goal},
        )
        data = (body.get("data") or [{}])[0]
        lo, hi = data.get("estimate_mau_lower_bound"), data.get("estimate_mau_upper_bound")
        if lo is None and hi is None:
            return None
        return {"audiencia_min": lo, "audiencia_max": hi, "listo": data.get("estimate_ready")}

    @staticmethod
    def _check(res: httpx.Response) -> dict[str, Any]:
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

    async def create_adcreative(self, ad_account: str, params: dict[str, Any]) -> str | None:
        return (await self._post(f"{ad_account}/adcreatives", params)).get("id")

    async def create_ad(self, ad_account: str, params: dict[str, Any]) -> str | None:
        return (await self._post(f"{ad_account}/ads", params)).get("id")

    async def update_status(self, object_id: str, status: str) -> None:
        """ACTIVE | PAUSED sobre una campaña, conjunto de anuncios o anuncio."""
        await self._post(object_id, {"status": status})

    async def effective_statuses(self, ids: list[str]) -> dict[str, str]:
        """Estado real (effective_status) de varios objetos en UNA llamada (Batch API).

        Desde la v26 Meta ya no acepta `?ids=`: se usa una petición por lotes (máx. 50)."""
        if not ids:
            return {}
        lote = [{"method": "GET", "relative_url": f"{i}?fields=effective_status"} for i in ids[:50]]
        resp: Any = await self._request("POST", "", {"batch": lote, "include_headers": False})
        out: dict[str, str] = {}
        for i, r in zip(ids, resp if isinstance(resp, list) else [], strict=False):
            if not isinstance(r, dict) or r.get("code") != 200:
                continue
            try:
                estado = json.loads(r.get("body") or "{}").get("effective_status")
            except ValueError:
                estado = None
            if estado:
                out[i] = estado
        return out

    async def set_spend_cap(self, campaign_id: str, cap_minor: int) -> None:
        """Tope de gasto de por vida de la campaña (unidad mínima de la moneda)."""
        await self._post(campaign_id, {"spend_cap": cap_minor})

    # ---- Ciclo adaptativo: métricas y ajustes de presupuesto ----

    async def insights(self, ad_id: str, since: date, until: date) -> list[dict[str, Any]]:
        """Métricas diarias de un anuncio (una fila por día con entrega)."""
        body = await self._get(
            f"{ad_id}/insights",
            {
                "fields": "impressions,reach,clicks,spend,actions",
                "time_increment": 1,
                "time_range": {"since": since.isoformat(), "until": until.isoformat()},
                "limit": 100,
            },
        )
        return list(body.get("data", []))

    async def update_adset_budget(
        self, adset_id: str, *, daily_minor: int | None = None, lifetime_minor: int | None = None
    ) -> None:
        params: dict[str, Any] = {}
        if daily_minor is not None:
            params["daily_budget"] = daily_minor
        if lifetime_minor is not None:
            params["lifetime_budget"] = lifetime_minor
        if params:
            await self._post(adset_id, params)

    async def upload_image(self, ad_account: str, filename: str, data: bytes) -> dict[str, str]:
        """Sube la imagen a la biblioteca de la cuenta publicitaria → {hash, url}."""
        body = await self._request(
            "POST",
            f"{ad_account}/adimages",
            {"bytes": base64.b64encode(data).decode(), "name": filename},
            timeout=60,
        )
        img = next(iter((body.get("images") or {}).values()), {})
        if not img.get("hash"):
            raise MetaApiError(f"Meta no devolvió el hash de la imagen: {str(body)[:200]}")
        return {"hash": img["hash"], "url": img.get("url") or img.get("permalink_url") or ""}
