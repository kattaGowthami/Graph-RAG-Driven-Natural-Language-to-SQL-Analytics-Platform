"""Life of a data change: proposed -> previewed -> reviewed by a person -> applied.

    pending ──approve──► applying ──► applied | failed
       │ ▲
       │ └── edit (new preview, new revision)
       ├── reject (reviewer)   ► rejected
       └── cancel (requester)  ► cancelled

"applying" is saved before the business database is touched. If the server dies in between, the request stays there for
a person to check: it is never applied twice.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.datasources.change_writer import ChangeDrift, ChangeError, ChangePreview, ChangeWriter, get_change_writer
from app.db.models import ChangeEvent, ChangeRequest, User
from app.schemas.agents import ChangeProposal
from app.services.metadata import load_catalog
from app.services.reference_date import clear_as_of_cache
from app.services.sql_validator import ChangePlan, validate_change

log = logging.getLogger(__name__)
CAN_REQUEST = ("editor", "admin")


class ReviewError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


def primary_keys() -> dict[str, str]:
    return {t.name: t.primary_key for t in load_catalog().tables if t.primary_key}


def plan_change(sql: str) -> ChangePlan:
    plan, error = validate_change(sql, allowed_tables=load_catalog().table_names,
                                  schema=get_settings().domain_schema, primary_keys=primary_keys())
    if plan is None:
        raise ChangeError(error or "Invalid change.")
    return plan


def db_error(e: DBAPIError) -> str:
    return " ".join(str(e.orig).split("\n")[:3]).strip()[:600]


def _writer() -> ChangeWriter:
    writer = get_change_writer()
    if writer is None:
        raise ReviewError(409, "Data changes are switched off on this server (DOMAIN_WRITE_URL is not set).")
    return writer


def _preview(plan: ChangePlan) -> ChangePreview:
    return _writer().preview(plan, primary_keys().get(plan.table))


def _event(db: Session, change: ChangeRequest, actor_id: uuid.UUID, action: str, note: str | None = None) -> None:
    db.add(ChangeEvent(change_id=change.id, actor_id=actor_id, action=action, note=note or None, sql=change.sql))


def save_proposal(db: Session, proposal: ChangeProposal, *, run_id: uuid.UUID, user_id: uuid.UUID,
                  request_text: str) -> ChangeRequest:
    change = ChangeRequest(
        run_id=run_id, requested_by=user_id, request_text=request_text, explanation=proposal.explanation,
        operation=proposal.operation, target_table=proposal.table, original_sql=proposal.sql, sql=proposal.sql,
        affected_rows=proposal.affected_rows, before_rows=proposal.before_rows, after_rows=proposal.after_rows,
        status="pending", revision=1)
    db.add(change)
    db.flush()
    _event(db, change, user_id, "requested")
    db.flush()
    return change


def _pending(db: Session, change_id: uuid.UUID, revision: int | None = None) -> ChangeRequest:
    """Lock the request, so two reviewers cannot act on it at the same moment."""
    change = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_id).with_for_update()
                       .execution_options(populate_existing=True))
    if change is None:
        raise ReviewError(404, "Change request not found")
    if change.status != "pending":
        raise ReviewError(409, f"This request is already {change.status}.")
    if revision is not None and change.revision != revision:
        raise ReviewError(409, "This request was updated while you were looking at it. Check the new version.")
    return change


def approval_blocked(change: ChangeRequest, user: User) -> str | None:
    """Two people for every change: whoever asked for it, or wrote the current SQL, cannot also approve it."""
    if get_settings().allow_self_approval:
        return None
    if change.requested_by == user.id:
        return "You asked for this change yourself, so another admin has to approve it."
    last_edit = next((e for e in reversed(change.events) if e.action == "edited"), None)
    if last_edit is not None and last_edit.actor_id == user.id:
        return "You wrote the current SQL, so another admin has to approve it."
    return None


def _store_preview(change: ChangeRequest, plan: ChangePlan, preview: ChangePreview) -> None:
    change.sql, change.operation, change.target_table = plan.sql, plan.operation, plan.table
    change.before_rows, change.after_rows = preview.before, preview.after
    change.affected_rows = preview.affected
    change.revision += 1


def edit_change(db: Session, change_id: uuid.UUID, admin: User, sql: str, revision: int) -> ChangeRequest:
    """A reviewer rewrites the SQL. It goes through the same checks and gets a new preview; it is not applied yet."""
    change = _pending(db, change_id, revision)
    try:
        plan = plan_change(sql)
        preview = _preview(plan)
    except ChangeError as e:
        raise ReviewError(422, str(e)) from e
    except DBAPIError as e:
        raise ReviewError(422, f"The database refused this change: {db_error(e)}") from e
    _store_preview(change, plan, preview)
    _event(db, change, admin.id, "edited")
    db.commit()
    db.expire(change, ["events"])
    return change


def approve_change(db: Session, change_id: uuid.UUID, admin: User, revision: int, note: str | None) -> ChangeRequest:
    change = _pending(db, change_id, revision)
    if reason := approval_blocked(change, admin):
        raise ReviewError(403, reason)
    writer = _writer()
    try:
        plan = plan_change(change.sql)  # check again: never trust stored SQL
    except ChangeError as e:
        raise ReviewError(422, str(e)) from e
    pk = primary_keys().get(plan.table)

    change.status = "applying"
    _event(db, change, admin.id, "approved", note)
    db.commit()
    try:
        writer.apply(plan, pk, before=change.before_rows, after=change.after_rows)
    except ChangeDrift:
        return _reopen_after_drift(db, change, admin, plan)
    except (ChangeError, DBAPIError) as e:
        if isinstance(e, DBAPIError) and e.connection_invalidated:
            # The connection died: the save may or may not have gone through. Do not claim either; stay "applying".
            change.error = "The database connection was lost while saving. Check the rows before asking again."
            _event(db, change, admin.id, "unknown", change.error)
            db.commit()
            return change
        change.status = "failed"
        change.error = db_error(e) if isinstance(e, DBAPIError) else str(e)
        _event(db, change, admin.id, "failed", change.error)
        db.commit()
        return change
    change.status = "applied"
    _event(db, change, admin.id, "applied")
    db.commit()
    clear_as_of_cache()
    return change


def _reopen_after_drift(db: Session, change: ChangeRequest, admin: User, plan: ChangePlan) -> ChangeRequest:
    """The rows are not what the reviewer saw: nothing was applied. Show the new state and ask again."""
    try:
        _store_preview(change, plan, _preview(plan))
    except (ChangeError, DBAPIError) as e:
        change.status = "failed"
        change.error = db_error(e) if isinstance(e, DBAPIError) else str(e)
        _event(db, change, admin.id, "failed", change.error)
        db.commit()
        return change
    change.status = "pending"
    _event(db, change, admin.id, "preview_refreshed", "The data had changed, so nothing was applied.")
    db.commit()
    raise ReviewError(409, "The data changed after this preview was made, so nothing was applied. "
                           "Check the refreshed preview and approve again.")


def close_change(db: Session, change_id: uuid.UUID, user: User, action: str, note: str | None) -> ChangeRequest:
    """action: rejected (by a reviewer) or cancelled (by the person who asked)."""
    change = _pending(db, change_id)
    if action == "cancelled" and change.requested_by != user.id:
        raise ReviewError(403, "Only the person who asked can cancel this request.")
    change.status = action
    _event(db, change, user.id, action, note)
    db.commit()
    return change
