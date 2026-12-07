"""Authentication: password hashing, JWT, FastAPI role dependencies — owner: core."""

from app.auth.deps import get_current_user, require_roles
from app.auth.security import create_access_token, decode_token, hash_password, verify_password

__all__ = [
    "create_access_token",
    "decode_token",
    "get_current_user",
    "hash_password",
    "require_roles",
    "verify_password",
]
