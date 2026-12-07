import json
import logging
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.auth.deps import CurrentUser
from app.db.session import DbSession, get_sessionmaker
from app.services import chat as chat_service
from app.services.serializers import message_out

log = logging.getLogger("querymind.api.chat")
router = APIRouter(prefix="/chat", tags=["chat"])


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    datasource_id: int
    conversation_id: int | None = None
    ui_language: Literal["fr", "en"] = "fr"


@router.post("/ask")
async def ask(body: AskIn, db: DbSession, user: CurrentUser) -> dict:
    ctx = chat_service.prepare(
        db, user, body.question, body.datasource_id, body.conversation_id, body.ui_language
    )
    result = await chat_service.run_ask(ctx)
    msg = chat_service.persist(
        db,
        user_id=user.id,
        user_email=user.email,
        datasource_id=body.datasource_id,
        conversation_id=body.conversation_id,
        result=result,
    )
    return message_out(msg)


def _sse(event: dict) -> dict:
    return {"data": json.dumps(event, ensure_ascii=False, default=str)}


@router.post("/ask/stream")
async def ask_stream(body: AskIn, db: DbSession, user: CurrentUser):
    # validation (404 datasource / conversation) happens before the stream starts
    ctx = chat_service.prepare(
        db, user, body.question, body.datasource_id, body.conversation_id, body.ui_language
    )
    user_id, user_email = user.id, user.email

    async def events():
        async for kind, payload in chat_service.stream_events(ctx):
            if kind == "stage":
                yield _sse(payload)
                continue
            session = get_sessionmaker()()
            try:
                msg = chat_service.persist(
                    session,
                    user_id=user_id,
                    user_email=user_email,
                    datasource_id=body.datasource_id,
                    conversation_id=body.conversation_id,
                    result=payload,
                )
                out = message_out(msg)
            except Exception as exc:  # noqa: BLE001
                log.exception("persisting streamed answer failed")
                yield _sse({"type": "error", "error": f"Erreur d'enregistrement : {exc}"})
                return
            finally:
                session.close()
            if kind == "error":
                yield _sse({"type": "error", "error": payload.error, "message": out})
            else:
                yield _sse({"type": "result", "message": out})

    return EventSourceResponse(events(), ping=15)
