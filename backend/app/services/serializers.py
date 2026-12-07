"""DB row -> JSON shapes of CONTRACT §5/§6."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.engine import make_url

from app.ai.contracts import AskResult, DataSourceInfo
from app.db.models import Conversation, DataSource, Message, User, Widget


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat(timespec="seconds") + "Z"


def user_out(user: User) -> dict[str, Any]:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role}


def mask_url(url: str) -> str:
    try:
        parsed = make_url(url)
    except Exception:  # noqa: BLE001
        return "***"
    if parsed.password is None:
        return url  # nothing secret (e.g. sqlite file path); keep it readable
    return parsed.render_as_string(hide_password=True)


def datasource_out(ds: DataSource) -> dict[str, Any]:
    return {
        "id": ds.id,
        "name": ds.name,
        "dialect": ds.dialect,
        "url": mask_url(ds.url),
        "is_demo": ds.is_demo,
        "created_at": iso(ds.created_at),
    }


def datasource_info(ds: DataSource) -> DataSourceInfo:
    return DataSourceInfo(id=ds.id, name=ds.name, dialect=ds.dialect, url=ds.url)  # type: ignore[arg-type]


def dump_result(result: AskResult) -> dict[str, Any]:
    return result.model_dump(mode="json")


def message_out(msg: Message) -> dict[str, Any]:
    base = dict(msg.result or {})
    try:  # fill AskResult defaults for partially stored results, keep extra keys
        normalized = AskResult.model_validate({"status": "error", "question": msg.question} | base)
        base = base | normalized.model_dump(mode="json")
    except Exception:  # noqa: BLE001
        pass
    base.update(
        {
            "id": msg.id,
            "conversation_id": msg.conversation_id,
            "created_at": iso(msg.created_at),
            "feedback": msg.feedback,
        }
    )
    return base


def conversation_summary(conv: Conversation) -> dict[str, Any]:
    return {
        "id": conv.id,
        "title": conv.title,
        "datasource_id": conv.datasource_id,
        "favorite": conv.favorite,
        "created_at": iso(conv.created_at),
        "updated_at": iso(conv.updated_at),
    }


def widget_out(w: Widget) -> dict[str, Any]:
    return {
        "id": w.id,
        "dashboard_id": w.dashboard_id,
        "title": w.title,
        "question": w.question,
        "message_id": w.message_id,
        "sql": w.sql,
        "datasource_id": w.datasource_id,
        "chart": w.chart,
        "result": w.result,
        "refreshed_at": iso(w.refreshed_at),
        "position": w.position,
    }
