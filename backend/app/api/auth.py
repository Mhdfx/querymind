from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

from app.auth.deps import CurrentUser
from app.auth.security import create_access_token, verify_password
from app.config import get_settings
from app.db.models import User
from app.db.session import DbSession
from app.services.seed import SEED_USERS
from app.services.serializers import user_out

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login")
def login(body: LoginIn, db: DbSession) -> dict:
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.strip().lower()))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email ou mot de passe incorrect")
    token = create_access_token(user.id, user.role)
    return {"access_token": token, "token_type": "bearer", "user": user_out(user)}


@router.get("/me")
def me(user: CurrentUser) -> dict:
    return user_out(user)


@router.get("/dev-accounts")
def dev_accounts() -> list[dict]:
    if get_settings().app_env != "dev":
        raise HTTPException(status_code=404, detail="Not found")
    return [{"email": u["email"], "role": u["role"], "name": u["name"]} for u in SEED_USERS]
