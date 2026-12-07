"""Role -> SecurityPolicy mapping (single source: ``policy_for``).

Per-role permissions live in the ``role_permissions`` table (seeded with the defaults below,
editable by admins via /api/admin/permissions). A row with ``datasource_id`` set overrides the
role default (``datasource_id`` NULL) for that datasource.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.contracts import SecurityPolicy
from app.config import get_settings
from app.db.models import DataSource, RolePermission, User
from app.services.demo_bridge import hidden_for_metier, sensitive_columns

ROLES = ("admin", "analyst", "metier")


def _minus(a: dict[str, list[str]], b: dict[str, list[str]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for table, cols in a.items():
        rest = [c for c in cols if c not in b.get(table, [])]
        if rest:
            out[table] = rest
    return out


def default_permissions(role: str) -> dict[str, Any]:
    """Seed defaults. metier: salary hidden + all sensitive columns masked; analyst: PII masked
    (sees salaries); admin: nothing restricted."""
    sensitive = sensitive_columns()
    if role == "metier":
        return {
            "allowed_tables": None,
            "hidden_columns": hidden_for_metier(),
            "masked_columns": sensitive,
        }
    if role == "analyst":
        return {
            "allowed_tables": None,
            "hidden_columns": {},
            "masked_columns": _minus(sensitive, hidden_for_metier()),
        }
    return {"allowed_tables": None, "hidden_columns": {}, "masked_columns": {}}


def get_permission_row(db: Session, role: str, datasource_id: int | None) -> RolePermission | None:
    if datasource_id is not None:
        row = db.scalar(
            select(RolePermission).where(
                RolePermission.role == role, RolePermission.datasource_id == datasource_id
            )
        )
        if row is not None:
            return row
    return db.scalar(
        select(RolePermission).where(RolePermission.role == role, RolePermission.datasource_id.is_(None))
    )


def policy_for(user: User, datasource: DataSource | None, db: Session | None = None) -> SecurityPolicy:
    settings = get_settings()
    perms: dict[str, Any] | None = None
    if db is not None:
        row = get_permission_row(db, user.role, datasource.id if datasource is not None else None)
        if row is not None:
            perms = {
                "allowed_tables": row.allowed_tables,
                "hidden_columns": row.hidden_columns or {},
                "masked_columns": row.masked_columns or {},
            }
    if perms is None:
        perms = default_permissions(user.role)
    return SecurityPolicy(
        role=user.role,  # type: ignore[arg-type]
        allowed_tables=perms["allowed_tables"],
        hidden_columns=perms["hidden_columns"],
        masked_columns=perms["masked_columns"],
        max_rows=settings.max_rows,
        timeout_s=settings.query_timeout_s,
    )


def seed_default_permissions(db: Session) -> None:
    for role in ROLES:
        if get_permission_row(db, role, None) is None:
            db.add(RolePermission(role=role, datasource_id=None, **default_permissions(role)))
    db.commit()
