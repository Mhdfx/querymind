"""Application settings (owned by the lead). Read from environment / backend/.env."""
from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
REPO_DIR = BACKEND_DIR.parent

DEFAULT_JWT_SECRET = "dev-only-change-me"
MIN_JWT_SECRET_BYTES = 32
DEV_SECRET_FILE = DATA_DIR / ".jwt_secret"

log = logging.getLogger("querymind.config")


class InsecureConfigError(RuntimeError):
    """Raised at startup when a non-dev deployment runs with an unsafe configuration."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    app_env: str = "dev"  # dev | prod
    app_database_url: str = f"sqlite:///{(DATA_DIR / 'app.sqlite').as_posix()}"
    demo_database_path: str = str(DATA_DIR / "demo_distribution.sqlite")
    benchmark_path: str = str(REPO_DIR / "benchmark" / "questions.jsonl")

    # HS256 key, >= 32 bytes. Required outside dev; in dev a random per-install key is generated
    # and persisted in data/.jwt_secret when left at the default.
    jwt_secret: str = DEFAULT_JWT_SECRET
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

    # Outside dev the well-known demo accounts (password "password") are NOT seeded; set this to
    # create the admin account (admin@querymind.ma) with your own password (>= 12 characters).
    admin_password: str = ""


def _dev_jwt_secret() -> str:
    try:
        if DEV_SECRET_FILE.exists():
            existing = DEV_SECRET_FILE.read_text(encoding="utf-8").strip()
            if len(existing.encode("utf-8")) >= MIN_JWT_SECRET_BYTES:
                return existing
        DEV_SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        fresh = secrets.token_urlsafe(48)
        DEV_SECRET_FILE.write_text(fresh, encoding="utf-8")
        return fresh
    except OSError:  # read-only data dir: per-process key (tokens die on restart)
        return secrets.token_urlsafe(48)


def secure_settings(s: Settings) -> Settings:
    """Refuse to start outside dev with a default/short JWT secret; in dev never use the hard-coded one."""
    weak = not s.jwt_secret or s.jwt_secret == DEFAULT_JWT_SECRET or len(
        s.jwt_secret.encode("utf-8")) < MIN_JWT_SECRET_BYTES
    if s.app_env != "dev":
        if weak:
            raise InsecureConfigError(
                f"JWT_SECRET must be set to a random value of at least {MIN_JWT_SECRET_BYTES} bytes when "
                f"APP_ENV={s.app_env!r} (e.g. `python -c \"import secrets; print(secrets.token_urlsafe(48))\"`)."
            )
        return s
    if not s.jwt_secret or s.jwt_secret == DEFAULT_JWT_SECRET:
        s.jwt_secret = _dev_jwt_secret()
    elif weak:
        log.warning("JWT_SECRET is shorter than %d bytes; use a longer random value.", MIN_JWT_SECRET_BYTES)
    return s


@lru_cache
def get_settings() -> Settings:
    return secure_settings(Settings())
