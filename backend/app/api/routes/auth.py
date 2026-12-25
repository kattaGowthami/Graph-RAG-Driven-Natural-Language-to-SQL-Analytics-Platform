"""Sign up, log in, change password, and (admin) manage roles."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import DB, AdminUser, CurrentUser
from app.config import get_settings
from app.db.models import User
from app.schemas.api import AuthOut, Credentials, PasswordChange, RoleUpdate, SignupRequest, UserOut
from app.services.auth import create_token, hash_password, login_throttle, verify_password

router = APIRouter(prefix="/api")


def _signed_in(user: User) -> AuthOut:
    token, expires = create_token(user)
    return AuthOut(token=token, expires_at=expires, user=UserOut.model_validate(user))


@router.post("/auth/signup", response_model=AuthOut, status_code=201, tags=["auth"])
def signup(body: SignupRequest, db: DB) -> AuthOut:
    """Create an account (role: viewer). An account from before passwords existed gets its password here and keeps
    its chats."""
    username = body.username.lower()
    user = db.scalar(select(User).where(User.username == username).with_for_update())
    if user is not None and user.password_hash is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This username is taken. Log in instead, or pick another.")
    if user is None:
        if not get_settings().allow_signup:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign-up is closed. Ask an admin for an account.")
        user = User(username=username, display_name=body.display_name or body.username, role="viewer",
                    token_version=0)
        db.add(user)
    user.password_hash = hash_password(body.password)
    try:
        db.flush()
    except IntegrityError as e:  # two people signed up with the same name at the same moment
        raise HTTPException(status.HTTP_409_CONFLICT, "This username is taken.") from e
    db.refresh(user)
    return _signed_in(user)


@router.post("/auth/login", response_model=AuthOut, tags=["auth"])
def login(body: Credentials, db: DB) -> AuthOut:
    username = body.username.lower()
    if login_throttle.blocked(username):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong passwords. Try again in 5 minutes.")
    user = db.scalar(select(User).where(User.username == username))
    if user is not None and user.password_hash is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This account has no password yet. Choose 'Create account' with the same username to set "
                            "one. Your chats are kept.")
    if not verify_password(user.password_hash if user else None, body.password) or user is None:
        login_throttle.failed(username)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password.")
    login_throttle.succeeded(username)
    return _signed_in(user)


@router.post("/auth/password", response_model=AuthOut, tags=["auth"])
def change_password(body: PasswordChange, db: DB, user: CurrentUser) -> AuthOut:
    """Changes the password and signs out every other device."""
    if login_throttle.blocked(user.username):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong passwords. Try again in 5 minutes.")
    if not verify_password(user.password_hash, body.current_password):
        login_throttle.failed(user.username)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The current password is wrong.")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    db.flush()
    return _signed_in(user)


@router.get("/users/me", response_model=UserOut, tags=["users"])
def me(user: CurrentUser) -> User:
    return user


@router.get("/users", response_model=list[UserOut], tags=["users"])
def list_users(db: DB, admin: AdminUser) -> list[User]:
    return list(db.scalars(select(User).order_by(User.username)))


@router.patch("/users/{user_id}/role", response_model=UserOut, tags=["users"])
def set_role(user_id: uuid.UUID, body: RoleUpdate, db: DB, admin: AdminUser) -> User:
    if user_id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot change your own role.")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    user.role = body.role
    db.flush()
    return user
