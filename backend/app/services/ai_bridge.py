"""Late-bound access to the AI engine (app.ai, built by another module).

Functions are resolved at call time so tests can monkeypatch ``app.ai.<fn>`` and so the API still
starts (with clear 503 errors) if the engine is missing.
"""

from __future__ import annotations

import importlib
from typing import Any

from fastapi import HTTPException


class AIUnavailable(RuntimeError):
    pass


def get_ai_function(name: str) -> Any:
    try:
        module = importlib.import_module("app.ai")
    except Exception as exc:  # noqa: BLE001 - surface any import problem as "unavailable"
        raise AIUnavailable(f"AI engine unavailable: {exc}") from exc
    fn = getattr(module, name, None)
    if fn is None:
        raise AIUnavailable(f"AI engine does not provide {name}()")
    return fn


def ai_function_or_503(name: str) -> Any:
    try:
        return get_ai_function(name)
    except AIUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
