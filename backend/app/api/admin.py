from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import AdminUser, require_admin
from app.auth.security import hash_password
from app.db.models import AuditLog, DataSource, RolePermission, User
from app.db.session import DbSession
from app.services.audit import audit_out
from app.services.llm import PROVIDERS, effective_llm, get_overrides, set_overrides
from app.services.security import ROLES, get_permission_row
from app.services.serializers import user_out
from app.services.stats import compute_stats

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])

RoleName = Literal["admin", "analyst", "metier"]


class SettingsIn(BaseModel):
    llm_provider: Literal["demo", "anthropic", "ollama", ""] | None = None  # "" clears the override
    llm_model: str | None = Field(default=None, max_length=200)
    llm_fast_model: str | None = Field(default=None, max_length=200)


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+$")
    name: str = Field(min_length=1, max_length=255)
    role: RoleName
    password: str = Field(min_length=6, max_length=200)


class UserPatch(BaseModel):
    email: str | None = Field(default=None, min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+$")
    name: str | None = Field(default=None, min_length=1, max_length=255)
    role: RoleName | None = None
    password: str | None = Field(default=None, min_length=6, max_length=200)


class PermissionIn(BaseModel):
    role: RoleName
    datasource_id: int | None = None
    allowed_tables: list[str] | None = None
    hidden_columns: dict[str, list[str]] = Field(default_factory=dict)
    masked_columns: dict[str, list[str]] = Field(default_factory=dict)


# ---------- audit & stats ----------


@router.get("/audit")
def audit(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    status: Annotated[str | None, Query(max_length=20)] = None,
) -> list[dict]:
    stmt = select(AuditLog)
    if status:
        stmt = stmt.where(AuditLog.status == status)
    stmt = stmt.order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(limit).offset(offset)
    return [audit_out(a) for a in db.scalars(stmt)]


@router.get("/stats")
def stats(db: DbSession) -> dict:
    return compute_stats(db)


# ---------- runtime LLM settings ----------


def _settings_out(db: Session) -> dict:
    llm = effective_llm(db)
    return {
        "llm_provider": llm.provider,
        "llm_model": llm.model,
        "llm_fast_model": llm.fast_model,
        "overrides": get_overrides(db),
        "providers": list(PROVIDERS),
    }


@router.get("/settings")
def get_settings_route(db: DbSession) -> dict:
    return _settings_out(db)


@router.put("/settings")
def put_settings(body: SettingsIn, db: DbSession) -> dict:
    set_overrides(db, body.model_dump(exclude_unset=True))
    return _settings_out(db)


# ---------- users ----------


def _email_taken(db: Session, email: str, exclude_id: int | None = None) -> bool:
    stmt = select(User.id).where(func.lower(User.email) == email.lower())
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return db.scalar(stmt) is not None


@router.get("/users")
def list_users(db: DbSession) -> list[dict]:
    return [user_out(u) for u in db.scalars(select(User).order_by(User.id))]


@router.post("/users", status_code=201)
def create_user(body: UserCreate, db: DbSession) -> dict:
    email = body.email.strip().lower()
    if _email_taken(db, email):
        raise HTTPException(status_code=409, detail="Email already used")
    user = User(
        email=email, name=body.name.strip(), role=body.role, password_hash=hash_password(body.password)
    )
    db.add(user)
    db.commit()
    return user_out(user)


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatch, db: DbSession, admin: AdminUser) -> dict:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if body.email is not None:
        email = body.email.strip().lower()
        if _email_taken(db, email, exclude_id=user.id):
            raise HTTPException(status_code=409, detail="Email already used")
        user.email = email
    if body.name is not None:
        user.name = body.name.strip()
    if body.role is not None:
        if user.id == admin.id and body.role != "admin":
            raise HTTPException(status_code=400, detail="You cannot remove your own admin role")
        user.role = body.role
    if body.password:
        user.password_hash = hash_password(body.password)
    db.commit()
    return user_out(user)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, db: DbSession, admin: AdminUser) -> Response:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")
    db.delete(user)
    db.commit()
    return Response(status_code=204)


# ---------- role permissions (RBAC rules used by policy_for) ----------


def _perm_out(p: RolePermission) -> dict:
    return {
        "id": p.id,
        "role": p.role,
        "datasource_id": p.datasource_id,
        "allowed_tables": p.allowed_tables,
        "hidden_columns": p.hidden_columns or {},
        "masked_columns": p.masked_columns or {},
    }


@router.get("/permissions")
def list_permissions(db: DbSession) -> list[dict]:
    rows = db.scalars(select(RolePermission).order_by(RolePermission.datasource_id, RolePermission.role))
    order = {r: i for i, r in enumerate(ROLES)}
    return sorted(
        (_perm_out(p) for p in rows), key=lambda p: (p["datasource_id"] or 0, order.get(p["role"], 9))
    )


@router.put("/permissions")
def put_permission(body: PermissionIn, db: DbSession) -> dict:
    if body.datasource_id is not None and db.get(DataSource, body.datasource_id) is None:
        raise HTTPException(status_code=404, detail="Datasource not found")
    row = get_permission_row(db, body.role, body.datasource_id)
    if row is None or row.datasource_id != body.datasource_id:
        row = RolePermission(role=body.role, datasource_id=body.datasource_id)
        db.add(row)
    row.allowed_tables = body.allowed_tables
    row.hidden_columns = body.hidden_columns
    row.masked_columns = body.masked_columns
    db.commit()
    return _perm_out(row)
