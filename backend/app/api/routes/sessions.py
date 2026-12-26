"""Chat sessions: list, create, open with messages and results, rename, delete."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import delete, func, select

from app.api.dependencies import DB, CurrentUser
from app.db.models import ChangeRequest, ChatSession, Feedback, Message, QueryRun, RunMemory, User
from app.schemas.api import MessageOut, SessionCreate, SessionDetail, SessionOut, SessionUpdate
from app.services.chat_service import message_to_out, saved_past_answers

router = APIRouter(prefix="/api")


def _owned_session(db: DB, user: User, session_id: uuid.UUID) -> ChatSession:
    chat = db.get(ChatSession, session_id)
    if chat is None or chat.user_id != user.id or chat.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat session not found")
    return chat


@router.get("/sessions", response_model=list[SessionOut], tags=["sessions"])
def list_sessions(db: DB, user: CurrentUser, limit: int = 100) -> list[SessionOut]:
    questions = (select(func.count(QueryRun.id)).where(QueryRun.session_id == ChatSession.id)
                 .correlate(ChatSession).scalar_subquery())
    rows = db.execute(
        select(ChatSession, questions)
        .where(ChatSession.user_id == user.id, ChatSession.is_deleted.is_(False))
        .order_by(ChatSession.updated_at.desc())
        .limit(min(limit, 500))
    ).all()
    return [SessionOut.model_validate(chat).model_copy(update={"questions": n}) for chat, n in rows]


@router.post("/sessions", response_model=SessionOut, status_code=201, tags=["sessions"])
def create_session(body: SessionCreate, db: DB, user: CurrentUser) -> ChatSession:
    chat = ChatSession(user_id=user.id, title=body.title or "New chat")
    db.add(chat)
    db.flush()
    db.refresh(chat)
    return chat


@router.get("/sessions/{session_id}", response_model=SessionDetail, tags=["sessions"])
def get_session(session_id: uuid.UUID, db: DB, user: CurrentUser) -> SessionDetail:
    chat = _owned_session(db, user, session_id)
    msgs = db.scalars(select(Message).where(Message.session_id == chat.id).order_by(Message.created_at)).all()
    run_ids = [m.run_id for m in msgs if m.role == "assistant" and m.run_id]
    runs = {r.id: r for r in db.scalars(select(QueryRun).where(QueryRun.id.in_(run_ids)))} if run_ids else {}
    fbs = {
        f.run_id: f
        for f in db.scalars(select(Feedback).where(Feedback.run_id.in_(run_ids), Feedback.user_id == user.id))
    } if run_ids else {}
    changes = {c.run_id: c for c in db.scalars(select(ChangeRequest).where(ChangeRequest.run_id.in_(run_ids)))
               } if run_ids else {}
    messages: list[MessageOut] = []
    for m in msgs:
        run = runs.get(m.run_id) if m.role == "assistant" and m.run_id else None
        messages.append(message_to_out(m, run, fbs.get(m.run_id) if run else None,
                                       changes.get(m.run_id) if run else None,
                                       saved_past_answers(db, run) if run else None))
    return SessionDetail(id=chat.id, title=chat.title, created_at=chat.created_at, updated_at=chat.updated_at,
                         messages=messages)


@router.patch("/sessions/{session_id}", response_model=SessionOut, tags=["sessions"])
def rename_session(session_id: uuid.UUID, body: SessionUpdate, db: DB, user: CurrentUser) -> ChatSession:
    chat = _owned_session(db, user, session_id)
    chat.title = body.title.strip()
    db.flush()
    db.refresh(chat)
    return chat


@router.delete("/sessions/{session_id}", status_code=204, tags=["sessions"])
def delete_session(session_id: uuid.UUID, db: DB, user: CurrentUser) -> Response:
    chat = _owned_session(db, user, session_id)
    chat.is_deleted = True  # soft delete: logs stay for analytics
    db.execute(delete(RunMemory).where(RunMemory.run_id.in_(
        select(QueryRun.id).where(QueryRun.session_id == chat.id))))  # and the app forgets it
    return Response(status_code=204)
