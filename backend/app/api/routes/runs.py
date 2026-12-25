"""Runs (agent trace) and the feedback given on them."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from app.api.dependencies import DB, CurrentUser
from app.db.models import Feedback, QueryRun, User
from app.schemas.api import FeedbackIn, FeedbackOut, RunDetail

router = APIRouter(prefix="/api")


def _owned_run(db: DB, user: User, run_id: uuid.UUID) -> QueryRun:
    run = db.get(QueryRun, run_id)
    if run is None or run.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
    return run


@router.get("/runs/{run_id}", response_model=RunDetail, tags=["runs"])
def get_run(run_id: uuid.UUID, db: DB, user: CurrentUser) -> QueryRun:
    return _owned_run(db, user, run_id)


@router.put("/runs/{run_id}/feedback", response_model=FeedbackOut, tags=["runs"])
def put_feedback(run_id: uuid.UUID, body: FeedbackIn, db: DB, user: CurrentUser) -> Feedback:
    run = _owned_run(db, user, run_id)
    fb = db.scalar(select(Feedback).where(Feedback.run_id == run.id, Feedback.user_id == user.id))
    if fb is None:
        fb = Feedback(run_id=run.id, user_id=user.id, rating=body.rating)
        db.add(fb)
    fb.rating = body.rating
    fb.category = body.category
    fb.comment = body.comment
    db.flush()
    db.refresh(fb)
    return fb


@router.delete("/runs/{run_id}/feedback", status_code=204, tags=["runs"])
def delete_feedback(run_id: uuid.UUID, db: DB, user: CurrentUser) -> Response:
    run = _owned_run(db, user, run_id)
    fb = db.scalar(select(Feedback).where(Feedback.run_id == run.id, Feedback.user_id == user.id))
    if fb is not None:
        db.delete(fb)
    return Response(status_code=204)
