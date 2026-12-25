from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db.app_db import get_db
from app.db.models import User
from app.services.auth import read_token

DB = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False, description="Token returned by /api/auth/login")


def get_current_user(
    db: DB, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None
) -> User:
    """The user behind the signed token in the `Authorization: Bearer ...` header."""
    claims = read_token(credentials.credentials) if credentials else None
    user = db.get(User, claims[0]) if claims else None
    if user is None or claims is None or user.token_version != claims[1]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in.", headers={"WWW-Authenticate": "Bearer"})
    now = datetime.now(UTC)
    if user.last_seen_at is None or now - user.last_seen_at > timedelta(minutes=1):
        user.last_seen_at = now
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can do this.")
    return user


AdminUser = Annotated[User, Depends(get_admin)]
