import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.db.app_db import get_db
from app.db.models import User

DB = Annotated[Session, Depends(get_db)]


def get_current_user(db: DB, x_user_id: Annotated[uuid.UUID | None, Header()] = None) -> User:
    """Simple local identity: the UI sends the id returned by /api/users/login in the X-User-Id header."""
    if x_user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing X-User-Id header. Log in first.")
    user = db.get(User, x_user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown user. Log in again.")
    user.last_seen_at = datetime.now(UTC)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
