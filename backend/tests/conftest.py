"""Test isolation: never let a developer's backend/.env (e.g. LLM_PROVIDER=ollama) leak into tests.

Process env vars win over the .env file in pydantic-settings, so pinning them here makes every test
start from the documented defaults (offline demo provider, no network).
"""
import os

os.environ["LLM_PROVIDER"] = "demo"
os.environ["LLM_MODEL"] = ""
os.environ["LLM_FAST_MODEL"] = ""
os.environ["APP_ENV"] = "dev"
