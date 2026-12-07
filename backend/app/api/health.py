from fastapi import APIRouter

from app.db.session import DbSession
from app.services.llm import effective_llm

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: DbSession) -> dict:
    llm = effective_llm(db)
    return {
        "status": "ok",
        "llm_provider": llm.provider,
        "llm_model": llm.model,
        "llm_fast_model": llm.fast_model,
        "demo_mode": llm.provider == "demo",
    }
