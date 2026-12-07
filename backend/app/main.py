"""QueryMind FastAPI application — owner: core.

Run: ``cd backend && uv run uvicorn app.main:app --reload --port 8000``
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.config import get_settings
from app.db.session import get_sessionmaker, init_db
from app.services.seed import seed_all

log = logging.getLogger("querymind")


def create_app(database_url: str | None = None, build_demo: bool = True, seed: bool = True) -> FastAPI:
    """App factory. Tests pass a temporary ``database_url`` and ``build_demo=False``."""
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db(database_url or settings.app_database_url)
        if seed:
            db = get_sessionmaker()()
            try:
                seed_all(db, build_demo=build_demo)
            finally:
                db.close()
        yield

    app = FastAPI(
        title="QueryMind API",
        version="1.0.0",
        description="Conversational Text-to-SQL BI assistant (PFA-13, EMSI).",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )
    app.include_router(api_router)
    return app


app = create_app()
