"""Puerto LLM + adaptador Vertex AI (Gemini) vía REST, sin SDK.

El dominio solo conoce `LlmPort`: cambiar a un modelo open source es escribir otro adaptador.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.shared.gcp import access_token


class LlmError(Exception):
    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


@dataclass
class LlmResult:
    parts: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def function_calls(self) -> list[dict[str, Any]]:
        return [p["functionCall"] for p in self.parts if "functionCall" in p]

    @property
    def text(self) -> str:
        return "".join(p.get("text", "") for p in self.parts)


class LlmPort(Protocol):
    model: str

    async def generate(
        self,
        *,
        system: str,
        contents: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        response_schema: dict[str, Any] | None = None,
        max_output_tokens: int = 1024,
    ) -> LlmResult: ...


class VertexGeminiClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self._s = settings
        self._http = http
        self.model = settings.vertex_model

    @property
    def _url(self) -> str:
        s = self._s
        host = (
            "aiplatform.googleapis.com"
            if s.vertex_location == "global"
            else f"{s.vertex_location}-aiplatform.googleapis.com"
        )
        return (
            f"https://{host}/v1/projects/{s.gcp_project}"
            f"/locations/{s.vertex_location}/publishers/google/models/{s.vertex_model}"
            ":generateContent"
        )

    async def generate(
        self,
        *,
        system: str,
        contents: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        response_schema: dict[str, Any] | None = None,
        max_output_tokens: int = 1024,
    ) -> LlmResult:
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_output_tokens},
        }
        if self._s.ai_thinking_level:
            body["generationConfig"]["thinkingConfig"] = {
                "thinkingLevel": self._s.ai_thinking_level
            }
        if tools:
            body["tools"] = [{"functionDeclarations": tools}]
        if response_schema:
            body["generationConfig"]["responseMimeType"] = "application/json"
            body["generationConfig"]["responseSchema"] = response_schema

        client = self._http or httpx.AsyncClient(timeout=self._s.ai_timeout_s)
        try:
            token = await access_token(self._s, client)
            res = await client.post(
                self._url, json=body, headers={"Authorization": f"Bearer {token}"}
            )
        except httpx.HTTPError as exc:
            raise LlmError(f"Red con Vertex AI: {exc}", transient=True) from exc
        finally:
            if self._http is None:
                await client.aclose()

        if res.status_code >= 400:
            raise LlmError(
                f"Vertex AI {res.status_code}: {res.text[:300]}",
                transient=res.status_code in (429, 500, 502, 503, 504),
            )
        data = res.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise LlmError(f"Vertex AI sin candidatos: {str(data)[:300]}")
        usage = data.get("usageMetadata", {})
        return LlmResult(
            parts=candidates[0].get("content", {}).get("parts", []),
            input_tokens=int(usage.get("promptTokenCount", 0)),
            # Los tokens de razonamiento (Gemini 3) se facturan como salida.
            output_tokens=int(usage.get("candidatesTokenCount", 0))
            + int(usage.get("thoughtsTokenCount", 0)),
        )


def cost_usd(settings: Settings, input_tokens: int, output_tokens: int) -> float:
    return (
        input_tokens / 1_000_000 * settings.ai_price_input_per_mtok
        + output_tokens / 1_000_000 * settings.ai_price_output_per_mtok
    )
