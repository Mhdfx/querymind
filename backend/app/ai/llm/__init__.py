"""LLM provider layer: anthropic | ollama (text generation) and the offline demo engine."""
from __future__ import annotations

from ..contracts import LLMSettings
from .base import LLMError, LLMResponse, Provider, parse_json_object

__all__ = ["LLMError", "LLMResponse", "Provider", "get_provider", "parse_json_object"]


def get_provider(llm: LLMSettings) -> Provider | None:
    """Return the text provider for `llm`, or None in demo mode."""
    if llm.provider == "anthropic":
        from .anthropic_provider import DEFAULT_MODEL, AnthropicProvider

        model = llm.model if llm.model and llm.model != "demo" else DEFAULT_MODEL
        return AnthropicProvider(model, llm.fast_model)
    if llm.provider == "ollama":
        from .ollama_provider import DEFAULT_MODEL, OllamaProvider

        model = llm.model if llm.model and llm.model != "demo" else DEFAULT_MODEL
        return OllamaProvider(model, llm.fast_model)
    return None
