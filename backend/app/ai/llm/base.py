"""Provider interface: every LLM backend returns plain text + token usage."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any


class LLMError(Exception):
    """Provider failure (network, auth, refusal, unparsable output). Message is user-safe."""


@dataclass
class LLMResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    raw: Any = field(default=None, repr=False)


class Provider:
    """Abstract LLM provider.

    `system` is split in two parts so providers that support prompt caching can cache the stable
    prefix: `system_static` (instructions, identical across calls) and `system_context` (schema,
    dictionary, glossary — identical for a given datasource/role)."""

    name = "base"

    def __init__(self, model: str, fast_model: str | None = None) -> None:
        self.model = model
        self.fast_model = fast_model or model

    async def complete(
        self,
        *,
        system_static: str,
        system_context: str = "",
        messages: list[dict[str, str]],
        max_tokens: int = 2048,
        json_schema: dict[str, Any] | None = None,
        fast: bool = False,
    ) -> LLMResponse:  # pragma: no cover - interface
        raise NotImplementedError


def parse_json_object(text: str) -> dict[str, Any]:
    """Robustly extract the first JSON object from model output (code fences, prose around it)."""
    if not text:
        raise LLMError("Réponse vide du modèle.")
    s = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", s, re.S | re.I)
    if fence:
        s = fence.group(1).strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start = s.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(s)):
            ch = s[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(s[start : i + 1])
                        if isinstance(obj, dict):
                            return obj
                    except json.JSONDecodeError:
                        break
                    break
        start = s.find("{", start + 1)
    raise LLMError("Le modèle n'a pas renvoyé de JSON valide.")
