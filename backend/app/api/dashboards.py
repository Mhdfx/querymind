from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.messages import get_owned_message, message_datasource_id
from app.auth.deps import CurrentUser
from app.db.models import Dashboard, User, Widget, utcnow
from app.db.session import DbSession
from app.services.chat import get_datasource_or_404
from app.services.query import rerun, result_payload
from app.services.serializers import iso, widget_out

router = APIRouter(tags=["dashboards"])


class DashboardIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class WidgetIn(BaseModel):
    message_id: int
    title: str | None = Field(default=None, max_length=255)


class WidgetPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    position: int | None = None


def _dashboard_summary(d: Dashboard) -> dict:
    return {
        "id": d.id,
        "name": d.name,
        "widget_count": len(d.widgets),
        "created_at": iso(d.created_at),
        "updated_at": iso(d.updated_at),
    }


def get_owned_dashboard(db: Session, user: User, dashboard_id: int) -> Dashboard:
    d = db.get(Dashboard, dashboard_id)
    if d is None or d.user_id != user.id:
        raise HTTPException(status_code=404, detail="Dashboard not found")
    return d


def get_owned_widget(db: Session, user: User, widget_id: int) -> Widget:
    w = db.get(Widget, widget_id)
    if w is None or w.dashboard.user_id != user.id:
        raise HTTPException(status_code=404, detail="Widget not found")
    return w


@router.get("/dashboards")
def list_dashboards(db: DbSession, user: CurrentUser) -> list[dict]:
    rows = db.scalars(
        select(Dashboard).where(Dashboard.user_id == user.id).order_by(Dashboard.updated_at.desc())
    )
    return [_dashboard_summary(d) for d in rows]


@router.post("/dashboards", status_code=201)
def create_dashboard(body: DashboardIn, db: DbSession, user: CurrentUser) -> dict:
    d = Dashboard(user_id=user.id, name=body.name.strip())
    db.add(d)
    db.commit()
    return _dashboard_summary(d) | {"widgets": []}


@router.get("/dashboards/{dashboard_id}")
def get_dashboard(dashboard_id: int, db: DbSession, user: CurrentUser) -> dict:
    d = get_owned_dashboard(db, user, dashboard_id)
    return _dashboard_summary(d) | {"widgets": [widget_out(w) for w in d.widgets]}


@router.patch("/dashboards/{dashboard_id}")
def rename_dashboard(dashboard_id: int, body: DashboardIn, db: DbSession, user: CurrentUser) -> dict:
    d = get_owned_dashboard(db, user, dashboard_id)
    d.name, d.updated_at = body.name.strip(), utcnow()
    db.commit()
    return _dashboard_summary(d)


@router.delete("/dashboards/{dashboard_id}", status_code=204)
def delete_dashboard(dashboard_id: int, db: DbSession, user: CurrentUser) -> Response:
    d = get_owned_dashboard(db, user, dashboard_id)
    db.delete(d)
    db.commit()
    return Response(status_code=204)


@router.post("/dashboards/{dashboard_id}/widgets", status_code=201)
def add_widget(dashboard_id: int, body: WidgetIn, db: DbSession, user: CurrentUser) -> dict:
    d = get_owned_dashboard(db, user, dashboard_id)
    msg = get_owned_message(db, user, body.message_id)
    stored = msg.result or {}
    if not stored.get("sql") or stored.get("status") != "ok":
        raise HTTPException(status_code=400, detail="Only successful answers with SQL can be pinned")
    position = (db.scalar(select(func.max(Widget.position)).where(Widget.dashboard_id == d.id)) or 0) + 1
    chart = stored.get("chart") or {"type": "table"}
    w = Widget(
        dashboard_id=d.id,
        message_id=msg.id,
        title=(body.title or (chart.get("title") if isinstance(chart, dict) else None) or msg.question)[:255],
        question=msg.question,
        sql=stored["sql"],
        datasource_id=message_datasource_id(msg),
        chart=chart,
        result={k: stored.get(k) for k in ("columns", "rows", "row_count", "truncated", "masked_columns")},
        position=position,
    )
    d.updated_at = utcnow()
    db.add(w)
    db.commit()
    return widget_out(w)


@router.patch("/widgets/{widget_id}")
def patch_widget(widget_id: int, body: WidgetPatch, db: DbSession, user: CurrentUser) -> dict:
    w = get_owned_widget(db, user, widget_id)
    if body.title is not None:
        w.title = body.title.strip()
    if body.position is not None:
        w.position = body.position
    db.commit()
    return widget_out(w)


@router.post("/widgets/{widget_id}/refresh")
def refresh_widget(widget_id: int, db: DbSession, user: CurrentUser) -> dict:
    w = get_owned_widget(db, user, widget_id)
    if w.datasource_id is None:
        raise HTTPException(status_code=404, detail="The datasource of this widget no longer exists")
    ds = get_datasource_or_404(db, w.datasource_id)
    qr = rerun(db, user, ds, w.sql)
    w.result = result_payload(qr)
    w.refreshed_at = utcnow()
    db.commit()
    return widget_out(w)


@router.delete("/widgets/{widget_id}", status_code=204)
def delete_widget(widget_id: int, db: DbSession, user: CurrentUser) -> Response:
    w = get_owned_widget(db, user, widget_id)
    db.delete(w)
    db.commit()
    return Response(status_code=204)
