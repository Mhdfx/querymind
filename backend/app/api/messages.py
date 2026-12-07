import re
import time
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import AnalystUser, CurrentUser
from app.db.models import Message, User
from app.db.session import DbSession
from app.services import exports
from app.services.chat import apply_correction, get_datasource_or_404
from app.services.query import rerun
from app.services.serializers import message_out

router = APIRouter(prefix="/messages", tags=["messages"])


class FeedbackIn(BaseModel):
    rating: Literal[1, -1]
    comment: str | None = Field(default=None, max_length=2000)


class CorrectIn(BaseModel):
    sql: str = Field(min_length=1, max_length=20000)


def get_owned_message(db: Session, user: User, message_id: int) -> Message:
    msg = db.get(Message, message_id)
    if msg is None or msg.conversation.user_id != user.id:
        raise HTTPException(status_code=404, detail="Message not found")
    return msg


def message_datasource_id(msg: Message) -> int:
    ds_id = msg.conversation.datasource_id
    if ds_id is None:
        raise HTTPException(status_code=404, detail="The datasource of this message no longer exists")
    return ds_id


@router.get("/{message_id}")
def get_message(message_id: int, db: DbSession, user: CurrentUser) -> dict:
    return message_out(get_owned_message(db, user, message_id))


@router.post("/{message_id}/feedback")
def feedback(message_id: int, body: FeedbackIn, db: DbSession, user: CurrentUser) -> dict:
    msg = get_owned_message(db, user, message_id)
    msg.feedback = body.rating
    msg.feedback_comment = body.comment
    db.commit()
    return message_out(msg)


@router.post("/{message_id}/correct")
def correct(message_id: int, body: CorrectIn, db: DbSession, user: AnalystUser) -> dict:
    msg = get_owned_message(db, user, message_id)
    ds = get_datasource_or_404(db, message_datasource_id(msg))
    started = time.perf_counter()
    qr = rerun(db, user, ds, body.sql.strip())
    latency = int((time.perf_counter() - started) * 1000)
    return message_out(apply_correction(db, user, msg, ds, body.sql.strip(), qr, latency))


def _filename(msg: Message, fmt: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (msg.question or "export").lower()).strip("-")[:40] or "export"
    return f"querymind-{msg.id}-{slug}.{fmt}"


@router.get("/{message_id}/export")
def export(
    message_id: int,
    db: DbSession,
    user: CurrentUser,
    format: Annotated[Literal["csv", "xlsx", "pdf"], Query()] = "csv",
) -> Response:
    msg = get_owned_message(db, user, message_id)
    stored = msg.result or {}
    sql = stored.get("sql")
    if not sql:
        raise HTTPException(status_code=400, detail="This message has no SQL result to export")
    ds = get_datasource_or_404(db, message_datasource_id(msg))
    qr = rerun(db, user, ds, sql)  # fresh data, current user's policy
    columns = [c.name for c in qr.columns]
    meta = {
        "title": (stored.get("chart") or {}).get("title") or msg.question,
        "question": msg.question,
        "sql": qr.sql or sql,
        "explanation": stored.get("sql_explanation"),
        "summary": stored.get("summary"),
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
    }
    content = exports.render(format, columns, qr.rows, meta)
    return Response(
        content=content,
        media_type=exports.MEDIA_TYPES[format],
        headers={"Content-Disposition": f'attachment; filename="{_filename(msg, format)}"'},
    )
