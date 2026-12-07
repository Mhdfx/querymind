"""Local models through Ollama's native /api/chat HTTP API (httpx, non-streaming)."""
from __future__ import annotations

from typing import Any

import httpx

from ...config import get_settings
from .base import LLMError, LLMResponse, Provider

DEFAULT_MODEL = "qwen2.5-coder:3b"  # fits a 4 GB GPU


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, model: str | None = None, fast_model: str | None = None, base_url: str | None = None) -> None:
        super().__init__(model or DEFAULT_MODEL, fast_model)
        self.base_url = (base_url or get_settings().ollama_base_url or "http://localhost:11434").rstrip("/")

    async def complete(
        self,
        *,
        system_static: str,
        system_context: str = "",
        messages: list[dict[str, str]],
        max_tokens: int = 2048,
        json_schema: dict[str, Any] | None = None,
        fast: bool = False,
    ) -> LLMResponse:
        model = self.fast_model if fast else self.model
        system = system_static + ("\n\n" + system_context if system_context else "")
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
            "options": {"temperature": 0, "num_predict": max_tokens, "num_ctx": 8192},
        }
        if json_schema is not None:
            payload["format"] = json_schema
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=5.0)) as client:
                r = await client.post(f"{self.base_url}/api/chat", json=payload)
        except httpx.ConnectError as e:
            raise LLMError(f"Ollama injoignable sur {self.base_url} : lancez `ollama serve`.") from e
        except httpx.TimeoutException as e:
            raise LLMError("Ollama a mis trop de temps à répondre.") from e
        if r.status_code == 404:
            raise LLMError(f"Modèle Ollama introuvable : {model} (faites `ollama pull {model}`).")
        if r.status_code >= 400:
            raise LLMError(f"Erreur Ollama ({r.status_code}) : {r.text[:200]}")
        data = r.json()
        text = ((data.get("message") or {}).get("content")) or ""
        return LLMResponse(text=text, input_tokens=int(data.get("prompt_eval_count") or 0),
                           output_tokens=int(data.get("eval_count") or 0), model=model, raw=data)
