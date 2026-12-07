"""Local models through Ollama's native /api/chat HTTP API (httpx, non-streaming)."""
from __future__ import annotations

from typing import Any

import httpx

from ...config import get_settings
from .base import LLMError, LLMResponse, Provider

DEFAULT_MODEL = "qwen2.5-coder:3b"  # fits a 4 GB GPU
JSON_TOKEN_CAP = 700  # structured (JSON) answers: SQL + explanation + follow-ups fit well below this
KEEP_ALIVE = "30m"  # keep the model in VRAM between questions (first load costs several seconds)
REQUEST_TIMEOUT_S = 90.0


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
        # Small local models under a forced JSON format sometimes loop (whitespace / repeated keys) until
        # num_predict is exhausted: ~70 s on a 4 GB GPU at 2048 tokens. A SQL answer needs < 500 tokens,
        # so cap structured calls hard, penalise repetition, and retry once with slight sampling.
        num_predict = min(max_tokens, JSON_TOKEN_CAP) if json_schema is not None else max_tokens
        in_tok = out_tok = 0
        data: dict[str, Any] = {}
        for attempt in range(2):
            payload: dict[str, Any] = {
                "model": model,
                "messages": [{"role": "system", "content": system}, *messages],
                "stream": False,
                "keep_alive": KEEP_ALIVE,
                "options": {"temperature": 0 if attempt == 0 else 0.3, "num_predict": num_predict,
                            "num_ctx": 8192, "repeat_penalty": 1.1},
            }
            if json_schema is not None:
                payload["format"] = json_schema
            data = await self._post(payload, model)
            in_tok += int(data.get("prompt_eval_count") or 0)
            out_tok += int(data.get("eval_count") or 0)
            if data.get("done_reason") != "length" or json_schema is None:
                break
        text = ((data.get("message") or {}).get("content")) or ""
        return LLMResponse(text=text, input_tokens=in_tok, output_tokens=out_tok, model=model, raw=data)

    async def _post(self, payload: dict[str, Any], model: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(REQUEST_TIMEOUT_S, connect=5.0)) as client:
                r = await client.post(f"{self.base_url}/api/chat", json=payload)
        except httpx.ConnectError as e:
            raise LLMError(f"Ollama injoignable sur {self.base_url} : lancez `ollama serve`.") from e
        except httpx.TimeoutException as e:
            raise LLMError("Ollama a mis trop de temps à répondre.") from e
        if r.status_code == 404:
            raise LLMError(f"Modèle Ollama introuvable : {model} (faites `ollama pull {model}`).")
        if r.status_code >= 400:
            raise LLMError(f"Erreur Ollama ({r.status_code}) : {r.text[:200]}")
        return r.json()
