"""Accounts: password hashing (Argon2), signed login tokens (JWT) and a brake on password guessing."""

from __future__ import annotations

import datetime as dt
import logging
import secrets
import threading
import time
import uuid
from functools import lru_cache
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import get_settings
from app.db.models import User

Role = Literal["viewer", "editor", "admin"]
_ALGORITHM = "HS256"
_hasher = PasswordHasher()
# Checked when the account does not exist, so a wrong username takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


@lru_cache
def _secret() -> str:
    configured = get_settings().auth_secret
    if configured is not None:
        value = configured.get_secret_value()
        if len(value) < 32:
            raise RuntimeError("AUTH_SECRET is too short: use at least 32 characters.")
        return value
    logging.getLogger(__name__).warning("AUTH_SECRET is not set: users must log in again after every restart.")
    return secrets.token_urlsafe(48)


def create_token(user: User) -> tuple[str, dt.datetime]:
    now = dt.datetime.now(dt.UTC)
    expires = now + dt.timedelta(hours=get_settings().auth_token_hours)
    # The role is not in the token: it is read from the database on every request, so role changes apply at once.
    return jwt.encode({"sub": str(user.id), "ver": user.token_version, "iat": now, "exp": expires},
                      _secret(), algorithm=_ALGORITHM), expires


def read_token(token: str) -> tuple[uuid.UUID, int] | None:
    try:
        claims = jwt.decode(token, _secret(), algorithms=[_ALGORITHM], options={"require": ["exp", "sub", "ver"]})
        return uuid.UUID(claims["sub"]), int(claims["ver"])
    except (jwt.PyJWTError, ValueError, TypeError):
        return None


class LoginThrottle:
    """Blocks a username for a while after too many wrong passwords. In memory, so per server process."""

    def __init__(self, max_failures: int = 8, window_s: float = 300.0) -> None:
        self.max_failures, self.window_s = max_failures, window_s
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> list[float]:
        cutoff = time.monotonic() - self.window_s
        return [t for t in self._failures.get(key, []) if t > cutoff]

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key)) >= self.max_failures

    def failed(self, key: str) -> None:
        with self._lock:
            self._failures[key] = [*self._recent(key), time.monotonic()]
            if len(self._failures) > 10_000:  # forget old names
                self._failures = {k: r for k in self._failures if (r := self._recent(k))}

    def succeeded(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


login_throttle = LoginThrottle()
