"""Application settings (owned by the lead). Read from environment / backend/.env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    app_env: str = "dev"  # dev | prod
    app_database_url: str = f"sqlite:///{(DATA_DIR / 'app.sqlite').as_posix()}"
    demo_database_path: str = str(DATA_DIR / "demo_distribution.sqlite")
    benchmark_path: str = str(REPO_DIR / "benchmark" / "questions.jsonl")

    jwt_secret: str = "dev-only-change-me"
    jwt_expire_minutes: int = 60 * 12
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # LLM: demo (offline, no key) | anthropic | ollama
    llm_provider: str = "demo"
    llm_model: str = ""  # empty -> provider default (anthropic: claude-opus-5-5, ollama: qwen2.5-coder:3b)
    llm_fast_model: str = ""  # empty -> same as llm_model
    llm_effort: str = "low"  # anthropic output_config.effort for SQL generation
    ollama_base_url: str = "http://localhost:11434"

    max_rows: int = 1000
    query_timeout_s: float = 10.0
    max_correction_attempts: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()
