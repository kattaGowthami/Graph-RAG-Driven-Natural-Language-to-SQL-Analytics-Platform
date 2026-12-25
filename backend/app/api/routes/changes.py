"""Data change requests: list, open, edit, approve, reject, cancel."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.dependencies import DB, AdminUser, CurrentUser
from app.db.models import ChangeRequest, User
from app.schemas.api import ApproveIn, ChangeDetail, ChangeEdit, ChangeOut, ReviewNote
from app.services.change_requests import ReviewError, approval_blocked, approve_change, close_change, edit_change

router = APIRouter(prefix="/api/changes", tags=["changes"])


def _do(user: User, action: Callable[[], ChangeRequest]) -> ChangeDetail:
    try:
        change = action()
        return ChangeDetail.from_change(change, approval_blocked(change, user))
    except ReviewError as e:
        raise HTTPException(e.status_code, e.detail) from e


@router.get("", response_model=list[ChangeOut])
def list_changes(db: DB, user: CurrentUser, state: Literal["pending", "all"] = "all",
                 limit: int = 100) -> list[ChangeOut]:
    """Admins see every request, other users only their own."""
    q = select(ChangeRequest).order_by(ChangeRequest.created_at.desc()).limit(max(1, min(limit, 500)))
    if user.role != "admin":
        q = q.where(ChangeRequest.requested_by == user.id)
    if state == "pending":
        q = q.where(ChangeRequest.status == "pending")
    return [ChangeOut.from_change(c) for c in db.scalars(q)]


@router.get("/{change_id}", response_model=ChangeDetail)
def get_change(change_id: uuid.UUID, db: DB, user: CurrentUser) -> ChangeDetail:
    change = db.get(ChangeRequest, change_id)
    if change is None or (user.role != "admin" and change.requested_by != user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change request not found")
    return ChangeDetail.from_change(change, approval_blocked(change, user))


@router.put("/{change_id}/sql", response_model=ChangeDetail)
def edit(change_id: uuid.UUID, body: ChangeEdit, db: DB, admin: AdminUser) -> ChangeDetail:
    return _do(admin, lambda: edit_change(db, change_id, admin, body.sql, body.revision))


@router.post("/{change_id}/approve", response_model=ChangeDetail)
def approve(change_id: uuid.UUID, body: ApproveIn, db: DB, admin: AdminUser) -> ChangeDetail:
    return _do(admin, lambda: approve_change(db, change_id, admin, body.revision, body.note))


@router.post("/{change_id}/reject", response_model=ChangeDetail)
def reject(change_id: uuid.UUID, body: ReviewNote, db: DB, admin: AdminUser) -> ChangeDetail:
    return _do(admin, lambda: close_change(db, change_id, admin, "rejected", body.note))


@router.post("/{change_id}/cancel", response_model=ChangeDetail)
def cancel(change_id: uuid.UUID, db: DB, user: CurrentUser) -> ChangeDetail:
    return _do(user, lambda: close_change(db, change_id, user, "cancelled", None))
