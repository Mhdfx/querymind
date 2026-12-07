"""Effective LLM settings = runtime override (app_settings table) or environment."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.ai.contracts import LLMSettings
from app.config import get_settings
from app.db.models import AppSetting

PROVIDERS = ("demo", "anthropic", "ollama")
DEFAULT_MODELS = {"demo": "demo", "anthropic": "claude-opus-5-5", "ollama": "qwen2.5-coder:3b"}
KEYS = ("llm_provider", "llm_model", "llm_fast_model")


def get_overrides(db: Session) -> dict[str, str]:
    rows = db.query(AppSetting).filter(AppSetting.key.in_(KEYS)).all()
    return {r.key: r.value for r in rows if r.value}


def set_overrides(db: Session, values: dict[str, str | None]) -> None:
    for key in KEYS:
        if key not in values:
            continue
        value = (values[key] or "").strip()
        row = db.get(AppSetting, key)
        if not value:
            if row is not None:
                db.delete(row)
        elif row is None:
            db.add(AppSetting(key=key, value=value))
        else:
            row.value = value
    db.commit()


def effective_llm(db: Session | None) -> LLMSettings:
    env = get_settings()
    overrides = get_overrides(db) if db is not None else {}
    provider = overrides.get("llm_provider") or env.llm_provider or "demo"
    if provider not in PROVIDERS:
        provider = "demo"
    if "llm_provider" in overrides and overrides["llm_provider"] != env.llm_provider:
        # provider switched at runtime: env model names belong to the other provider
        model = overrides.get("llm_model") or DEFAULT_MODELS[provider]
        fast = overrides.get("llm_fast_model") or None
    else:
        model = overrides.get("llm_model") or env.llm_model or DEFAULT_MODELS[provider]
        fast = overrides.get("llm_fast_model") or env.llm_fast_model or None
    if provider == "demo":
        model, fast = "demo", None
    return LLMSettings(provider=provider, model=model, fast_model=fast)  # type: ignore[arg-type]
