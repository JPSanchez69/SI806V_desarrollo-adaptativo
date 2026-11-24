"""Imágenes de anuncio generadas con IA (Vertex AI), con autocrítica multimodal.

Solo se usan si el crédito de GCP cubre Vertex (ai_images_enabled). La foto del usuario
siempre tiene prioridad: esto es para quien no tiene una buena foto.

Flujo: prompt desde la intención de la campaña (producto, objetivo, público, rubro, textos)
→ imagen (gemini-3.1-flash-lite-image) → crítico (gemini-3.5-flash-lite mira la imagen y
puntúa 0–10 con una rúbrica de políticas de Meta) → si < 7, se regenera UNA vez con los
problemas encontrados. Topes: N imágenes por plan y USD de gasto global.
"""

import base64
import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.shared.gcp import access_token

UMBRAL = 7


class ImageGenError(Exception):
    pass


@dataclass
class GeneratedImage:
    data: bytes
    mime: str
    prompt: str
    puntaje: float | None = None
    problemas: list[str] = field(default_factory=list)
    intentos: int = 1
    costo_usd: float = 0.0
    latencia_ms: int = 0


class ImageGenPort(Protocol):
    async def generate(self, prompt: str) -> tuple[bytes, str]: ...
    async def critique(self, data: bytes, mime: str, contexto: str) -> dict[str, Any]: ...


def construir_prompt(ctx: dict[str, Any], correcciones: list[str] | None = None) -> str:
    """Prompt de la imagen desde la intención de la campaña (sin datos personales)."""
    partes = [
        "Fotografía publicitaria cuadrada (1:1), realista y de alta calidad, para un anuncio "
        "de Facebook e Instagram.",
        f"Negocio: {ctx.get('rubro') or 'pequeño negocio'} en {ctx.get('ciudad') or 'Perú'}.",
        f"Qué se ofrece: {ctx.get('oferta')}.",
        f"Objetivo de la campaña: {ctx.get('objetivo')}.",
    ]
    if ctx.get("publico"):
        partes.append(f"Público: {ctx['publico']}.")
    if ctx.get("mensaje"):
        partes.append(f"La imagen debe acompañar este mensaje: «{ctx['mensaje']}».")
    partes += [
        "El producto o servicio es el protagonista, en un entorno cotidiano y cercano, luz "
        "natural, colores cálidos y estilo auténtico (no de catálogo genérico).",
        "PROHIBIDO: cualquier texto, letra, número, monograma o iniciales; logos o marcas "
        "reales; marcas de agua; precios; personas identificables (si hay personas, de "
        "espaldas o desenfocadas); antes/después; contenido engañoso.",
    ]
    if correcciones:
        partes.append("Corrige estos problemas del intento anterior: " + "; ".join(correcciones))
    return " ".join(partes)


RUBRICA = (
    "Eres revisor de anuncios de Meta. Evalúa la imagen para este anuncio: {contexto}. "
    'Responde SOLO JSON: {{"puntaje": 0-10, "tiene_texto": bool, "coherente": bool, '
    '"problemas": [str]}}. Penaliza fuerte: texto, letras, números o monogramas visibles; '
    "logos o marcas reales; personas identificables; contenido engañoso o que incumpla las "
    "políticas de publicidad de Meta; poca coherencia con lo que se ofrece; baja calidad."
)


class VertexImageClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self._s = settings
        self._http = http

    def _url(self, model: str) -> str:
        s = self._s
        host = (
            "aiplatform.googleapis.com"
            if s.vertex_location == "global"
            else f"{s.vertex_location}-aiplatform.googleapis.com"
        )
        return (
            f"https://{host}/v1/projects/{s.gcp_project}/locations/{s.vertex_location}"
            f"/publishers/google/models/{model}:generateContent"
        )

    async def _post(self, model: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        client = self._http or httpx.AsyncClient(timeout=timeout)
        try:
            token = await access_token(self._s, client)
            res = await client.post(
                self._url(model), json=body, headers={"Authorization": f"Bearer {token}"}
            )
        except httpx.HTTPError as exc:
            raise ImageGenError(f"Vertex no respondió: {exc}") from exc
        finally:
            if self._http is None:
                await client.aclose()
        if res.status_code >= 400:
            raise ImageGenError(f"Vertex {res.status_code}: {res.text[:200]}")
        return res.json()

    async def generate(self, prompt: str) -> tuple[bytes, str]:
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": "1:1"},
            },
        }
        d = await self._post(self._s.ai_image_model, body, 90)
        for p in (d.get("candidates") or [{}])[0].get("content", {}).get("parts", []):
            if "inlineData" in p:
                return base64.b64decode(p["inlineData"]["data"]), p["inlineData"]["mimeType"]
        raise ImageGenError("Vertex no devolvió una imagen (posible filtro de seguridad)")

    async def critique(self, data: bytes, mime: str, contexto: str) -> dict[str, Any]:
        body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode()}},
                        {"text": RUBRICA.format(contexto=contexto)},
                    ],
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.1,
                "thinkingConfig": {"thinkingLevel": "LOW"},
            },
        }
        d = await self._post(self._s.vertex_model, body, 60)
        usage = d.get("usageMetadata", {})
        try:
            out = json.loads(d["candidates"][0]["content"]["parts"][0]["text"])
        except (KeyError, IndexError, ValueError) as exc:
            raise ImageGenError("El crítico no devolvió JSON") from exc
        out["_tokens"] = (
            int(usage.get("promptTokenCount", 0)),
            int(usage.get("candidatesTokenCount", 0)),
        )
        return out


def _costo_critica(s: Settings, tokens: tuple[int, int] | None) -> float:
    if not tokens:
        return 0.0
    return (
        tokens[0] / 1_000_000 * s.ai_price_input_per_mtok
        + tokens[1] / 1_000_000 * s.ai_price_output_per_mtok
    )


async def generar_con_autocritica(
    gen: ImageGenPort, s: Settings, ctx: dict[str, Any], *, max_intentos: int = 2
) -> GeneratedImage:
    """Genera y revisa; si el puntaje es bajo, regenera una vez con las correcciones."""
    t0 = time.monotonic()
    contexto = (
        f"{ctx.get('oferta')} ({ctx.get('rubro') or 'negocio'}, {ctx.get('ciudad') or 'Perú'})"
    )
    mejor: GeneratedImage | None = None
    correcciones: list[str] | None = None
    costo = 0.0
    for intento in range(1, max_intentos + 1):
        prompt = construir_prompt(ctx, correcciones)
        data, mime = await gen.generate(prompt)
        costo += s.ai_image_price_usd
        try:
            crit = await gen.critique(data, mime, contexto)
        except ImageGenError:
            crit = {"puntaje": None, "problemas": ["no se pudo revisar automáticamente"]}
        costo += _costo_critica(s, crit.get("_tokens"))
        puntaje = crit.get("puntaje")
        problemas = [str(p) for p in (crit.get("problemas") or [])][:5]
        actual = GeneratedImage(data, mime, prompt, puntaje, problemas, intento)
        if mejor is None or (puntaje or 0) > (mejor.puntaje or 0):
            mejor = actual
        if puntaje is not None and puntaje >= UMBRAL and not crit.get("tiene_texto"):
            break
        correcciones = problemas or ["mejora la coherencia con lo que se ofrece"]
    assert mejor is not None  # noqa: S101 — siempre hay al menos un intento
    mejor.intentos = intento
    mejor.costo_usd = round(costo, 6)
    mejor.latencia_ms = int((time.monotonic() - t0) * 1000)
    return mejor
