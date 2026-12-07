from typing import Annotated

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.auth.deps import CurrentUser
from app.db.models import Conversation, Message
from app.db.session import DbSession
from app.services.chat import get_owned_conversation
from app.services.serializers import conversation_summary, message_out

router = APIRouter(prefix="/conversations", tags=["conversations"])


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    favorite: bool | None = None


@router.get("")
def list_conversations(
    db: DbSession,
    user: CurrentUser,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> list[dict]:
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Conversation.title.ilike(like),
                Conversation.id.in_(select(Message.conversation_id).where(Message.question.ilike(like))),
            )
        )
    stmt = stmt.order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    return [conversation_summary(c) for c in db.scalars(stmt)]


@router.get("/{conversation_id}")
def get_conversation(conversation_id: int, db: DbSession, user: CurrentUser) -> dict:
    conv = get_owned_conversation(db, user, conversation_id)
    return conversation_summary(conv) | {"messages": [message_out(m) for m in conv.messages]}


@router.patch("/{conversation_id}")
def patch_conversation(
    conversation_id: int, body: ConversationPatch, db: DbSession, user: CurrentUser
) -> dict:
    conv = get_owned_conversation(db, user, conversation_id)
    if body.title is not None:
        conv.title = body.title.strip()
    if body.favorite is not None:
        conv.favorite = body.favorite
    db.commit()
    return conversation_summary(conv)


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, db: DbSession, user: CurrentUser) -> Response:
    conv = get_owned_conversation(db, user, conversation_id)
    db.delete(conv)
    db.commit()
    return Response(status_code=204)
