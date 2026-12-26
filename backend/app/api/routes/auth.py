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
from app.services.employees import find_employee, set_account_role

router = APIRouter(prefix="/api")


def _signed_in(user: User) -> AuthOut:
    token, expires = create_token(user)
    return AuthOut(token=token, expires_at=expires, user=UserOut.model_validate(user))


def _confirm_password(user: User, password: str) -> None:
    if login_throttle.blocked(user.username):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong passwords. Try again in 5 minutes.")
    if not verify_password(user.password_hash, password):
        login_throttle.failed(user.username)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The current password is wrong.")


@router.post("/auth/signup", response_model=AuthOut, status_code=201, tags=["auth"])
def signup(body: SignupRequest, db: DB) -> AuthOut:
    """Create an account. Someone on the employee list gets the role set there; everyone else starts as a viewer."""
    employee = find_employee(db, body.username)
    if employee is None and not get_settings().allow_signup:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign-up is closed. Ask an admin to add your username.")
    name = (body.display_name or "").strip() or (employee.name if employee else body.username)
    user = User(username=body.username, display_name=name, role=employee.role if employee else "viewer",
                token_version=0, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, "This username is taken. Log in instead, or pick another.") from e
    db.refresh(user)
    return _signed_in(user)


@router.post("/auth/login", response_model=AuthOut, tags=["auth"])
def login(body: Credentials, db: DB) -> AuthOut:
    if login_throttle.blocked(body.username):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong passwords. Try again in 5 minutes.")
    user = db.scalar(select(User).where(User.username == body.username))
    if not verify_password(user.password_hash if user else None, body.password) or user is None:
        login_throttle.failed(body.username)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password.")
    login_throttle.succeeded(body.username)
    return _signed_in(user)


@router.post("/auth/password", response_model=AuthOut, tags=["auth"])
def change_password(body: PasswordChange, db: DB, user: CurrentUser) -> AuthOut:
    """Changes the password and signs out every other device."""
    _confirm_password(user, body.current_password)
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
    set_account_role(db, user, body.role)
    return user
