"""REST routers (CONTRACT §5) — owner: core."""

from fastapi import APIRouter

from app.api import admin, auth, chat, conversations, dashboards, datasources, health, messages

api_router = APIRouter(prefix="/api")
for _module in (health, auth, datasources, chat, conversations, messages, dashboards, admin):
    api_router.include_router(_module.router)

__all__ = ["api_router"]
