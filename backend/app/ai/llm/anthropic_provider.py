"""Claude via the official `anthropic` SDK (AsyncAnthropic).

- No temperature / top_p / thinking budget (rejected by recent models); depth via output_config.effort.
- JSON through structured outputs (output_config.format json_schema) + robust parsing fallback.
- Prompt caching on the stable system prefix (instructions + schema block).
- stop_reason == "refusal" is surfaced as an LLMError."""
from __future__ import annotations

import os
from typing import Any

from ...config import BACKEND_DIR, get_settings
from .base import LLMError, LLMResponse, Provider

DEFAULT_MODEL = "claude-opus-5-5"
_EFFORTS = {"low", "medium", "high", "xhigh", "max"}
CREDENTIALS_HELP = (
    "Identifiants Anthropic manquants : définissez ANTHROPIC_API_KEY (backend/.env) "
    "ou exécutez `ant auth login`, ou passez LLM_PROVIDER=demo."
)

_CLIENT: Any = None


def _key_from_dotenv() -> str | None:
    """pydantic-settings reads backend/.env but does not export it: pick ANTHROPIC_API_KEY from there
    when it is not already in the process environment (the SDK only looks at os.environ)."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return None
    env = BACKEND_DIR / ".env"
    try:
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.strip().partition("=")
            if k.strip() == "ANTHROPIC_API_KEY" and v.strip():
                return v.strip().strip('"').strip("'")
    except OSError:
        return None
    return None


def _client() -> Any:
    global _CLIENT
    if _CLIENT is None:
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise LLMError("Le paquet `anthropic` n'est pas installé.") from e
        kwargs: dict[str, Any] = {}
        key = _key_from_dotenv()
        if key:
            kwargs["api_key"] = key
        try:
            _CLIENT = anthropic.AsyncAnthropic(timeout=60.0, max_retries=2, **kwargs)
        except Exception as e:  # noqa: BLE001 - missing credentials raise at construction on some versions
            raise LLMError(CREDENTIALS_HELP) from e
    return _CLIENT


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, model: str | None = None, fast_model: str | None = None) -> None:
        super().__init__(model or DEFAULT_MODEL, fast_model)
        effort = (get_settings().llm_effort or "low").lower()
        self.effort = effort if effort in _EFFORTS else "low"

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
        import anthropic

        system: list[dict[str, Any]] = [{"type": "text", "text": system_static}]
        if system_context:
            system.append({"type": "text", "text": system_context})
        system[-1]["cache_control"] = {"type": "ephemeral"}  # caches instructions + schema prefix
        output_config: dict[str, Any] = {"effort": self.effort}
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        model = self.fast_model if fast else self.model
        try:
            resp = await _client().messages.create(
                model=model,
                max_tokens=max(1024, max_tokens),
                system=system,
                messages=messages,
                output_config=output_config,
            )
        except LLMError:
            raise
        except anthropic.AuthenticationError as e:
            raise LLMError(CREDENTIALS_HELP) from e
        except anthropic.NotFoundError as e:
            raise LLMError(f"Modèle Anthropic introuvable : {model}.") from e
        except anthropic.RateLimitError as e:
            raise LLMError("Limite de débit Anthropic atteinte, réessayez dans un instant.") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Impossible de joindre l'API Anthropic (réseau).") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Erreur API Anthropic ({e.status_code}) : {getattr(e, 'message', e)}") from e
        except TypeError as e:  # credentials could not be resolved at request time
            if "auth" in str(e).lower() or "api_key" in str(e).lower():
                raise LLMError(CREDENTIALS_HELP) from e
            raise
        if resp.stop_reason == "refusal":
            raise LLMError("Le modèle a refusé de répondre à cette demande.")
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        u = resp.usage
        inp = int(getattr(u, "input_tokens", 0) or 0) + int(getattr(u, "cache_read_input_tokens", 0) or 0) \
            + int(getattr(u, "cache_creation_input_tokens", 0) or 0)
        return LLMResponse(text=text, input_tokens=inp, output_tokens=int(getattr(u, "output_tokens", 0) or 0),
                           model=model, raw=resp)
