"""HTTP routes: users, sessions, chat, runs/feedback, analytics, health."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import Float, case, cast, func, select

from app.api.deps import DB, CurrentUser
from app.config import get_settings
from app.datasources import get_datasource
from app.db.models import AgentStep, ChatSession, Feedback, Message, QueryRun, User
from app.llm import get_agent_llm
from app.schemas.api import (
    AgentModelOut,
    AgentStats,
    ChatRequest,
    ChatResponse,
    FeedbackIn,
    FeedbackOut,
    HealthOut,
    LoginRequest,
    MessageOut,
    OverviewStats,
    RunDetail,
    SessionCreate,
    SessionDetail,
    SessionOut,
    SessionUpdate,
    StreamEvent,
    UserOut,
    UserStats,
)
from app.services.chat_service import ChatError, message_to_out, run_chat_turn

router = APIRouter(prefix="/api")


# --------------------------------------------------------------------------- users


@router.post("/users/login", response_model=UserOut, tags=["users"])
def login(body: LoginRequest, db: DB) -> User:
    username = body.username.lower()
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(username=username, display_name=body.display_name or body.username)
        db.add(user)
        db.flush()
        db.refresh(user)
    return user


@router.get("/users/me", response_model=UserOut, tags=["users"])
def me(user: CurrentUser) -> User:
    return user


# --------------------------------------------------------------------------- sessions


def _owned_session(db: DB, user: User, session_id: uuid.UUID) -> ChatSession:
    chat = db.get(ChatSession, session_id)
    if chat is None or chat.user_id != user.id or chat.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat session not found")
    return chat


@router.get("/sessions", response_model=list[SessionOut], tags=["sessions"])
def list_sessions(db: DB, user: CurrentUser, limit: int = 100) -> list[ChatSession]:
    return list(db.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user.id, ChatSession.is_deleted.is_(False))
        .order_by(ChatSession.updated_at.desc())
        .limit(min(limit, 500))
    ))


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
    messages: list[MessageOut] = []
    for m in msgs:
        run = runs.get(m.run_id) if m.role == "assistant" and m.run_id else None
        messages.append(message_to_out(m, run, fbs.get(m.run_id) if run else None))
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
    return Response(status_code=204)


# --------------------------------------------------------------------------- chat


@router.post("/chat/stream", tags=["chat"])
def chat_stream(body: ChatRequest, user: CurrentUser) -> StreamingResponse:
    """Server-Sent Events: `session`, then `progress` per agent step, then `final` (or `error`)."""
    user_id = user.id
    events = run_chat_turn(user_id, body.question, body.session_id)
    try:  # surface ownership errors as HTTP errors before streaming starts
        first = next(events)
    except ChatError as e:
        raise HTTPException(e.status_code, e.detail) from e

    def sse() -> Iterator[str]:
        yield f"data: {first.model_dump_json()}\n\n"
        try:
            for event in events:
                yield f"data: {event.model_dump_json()}\n\n"
        except Exception as e:  # noqa: BLE001
            yield f"data: {StreamEvent(type='error', data={'detail': str(e)}).model_dump_json()}\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/chat", response_model=ChatResponse, tags=["chat"])
def chat(body: ChatRequest, user: CurrentUser) -> ChatResponse:
    final: StreamEvent | None = None
    try:
        for event in run_chat_turn(user.id, body.question, body.session_id):
            if event.type == "final":
                final = event
    except ChatError as e:
        raise HTTPException(e.status_code, e.detail) from e
    assert final is not None and final.data is not None
    d = final.data
    return ChatResponse(session_id=d["session_id"], session_title=d["session_title"],
                        user_message_id=d["user_message_id"],
                        assistant_message=MessageOut.model_validate(d["assistant_message"]))


# --------------------------------------------------------------------------- runs & feedback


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


# --------------------------------------------------------------------------- analytics


def _f(x: object) -> float | None:
    return round(float(x), 4) if x is not None else None


@router.get("/analytics/overview", response_model=OverviewStats, tags=["analytics"])
def analytics_overview(db: DB, user: CurrentUser) -> OverviewStats:
    data_runs = QueryRun.intent == "data_question"
    row = db.execute(select(
        func.count(QueryRun.id),
        func.avg(case((QueryRun.status.in_(["success", "answered"]), 1.0), else_=0.0)),
        func.avg(QueryRun.latency_ms),
        func.avg(case((data_runs, QueryRun.sql_attempts))),
        func.avg(case((data_runs, case((QueryRun.status == "success", case((QueryRun.sql_attempts == 1, 1.0),
                                                                           else_=0.0)), else_=0.0)))),
        func.coalesce(func.sum(QueryRun.prompt_tokens), 0),
        func.coalesce(func.sum(QueryRun.completion_tokens), 0),
    )).one()
    fb = db.execute(select(func.count(Feedback.id), func.avg(case((Feedback.rating == 1, 1.0), else_=0.0)))).one()
    return OverviewStats(
        users=db.scalar(select(func.count(User.id))) or 0,
        sessions=db.scalar(select(func.count(ChatSession.id))) or 0,
        runs=row[0] or 0,
        success_rate=_f(row[1]) or 0.0,
        avg_latency_ms=_f(row[2]),
        avg_sql_attempts=_f(row[3]),
        first_try_sql_success_rate=_f(row[4]),
        feedback_count=fb[0] or 0,
        thumbs_up_rate=_f(fb[1]),
        total_prompt_tokens=int(row[5]),
        total_completion_tokens=int(row[6]),
    )


@router.get("/analytics/agents", response_model=list[AgentStats], tags=["analytics"])
def analytics_agents(db: DB, user: CurrentUser) -> list[AgentStats]:
    rows = db.execute(
        select(
            AgentStep.agent, AgentStep.node, AgentStep.model,
            func.count(AgentStep.id),
            func.avg(case((AgentStep.status == "error", 1.0), else_=0.0)),
            func.avg(AgentStep.latency_ms),
            func.percentile_cont(0.95).within_group(cast(AgentStep.latency_ms, Float)),
            func.avg(AgentStep.prompt_tokens),
            func.avg(AgentStep.completion_tokens),
        )
        .group_by(AgentStep.agent, AgentStep.node, AgentStep.model)
        .order_by(AgentStep.agent, AgentStep.node)
    ).all()
    return [
        AgentStats(agent=r[0], node=r[1], model=r[2], calls=r[3], error_rate=_f(r[4]) or 0.0,
                   avg_latency_ms=_f(r[5]) or 0.0, p95_latency_ms=_f(r[6]), avg_prompt_tokens=_f(r[7]),
                   avg_completion_tokens=_f(r[8]))
        for r in rows
    ]


@router.get("/analytics/me", response_model=UserStats, tags=["analytics"])
def analytics_me(db: DB, user: CurrentUser) -> UserStats:
    runs = db.execute(select(
        func.count(QueryRun.id),
        func.count(case((QueryRun.status.in_(["success", "answered"]), 1))),
        func.count(case((QueryRun.status == "failed", 1))),
        func.coalesce(func.sum(QueryRun.prompt_tokens + QueryRun.completion_tokens), 0),
        func.max(QueryRun.started_at),
    ).where(QueryRun.user_id == user.id)).one()
    fb = db.execute(select(
        func.count(case((Feedback.rating == 1, 1))), func.count(case((Feedback.rating == -1, 1)))
    ).where(Feedback.user_id == user.id)).one()
    sessions = db.scalar(select(func.count(ChatSession.id)).where(ChatSession.user_id == user.id)) or 0
    return UserStats(user_id=user.id, username=user.username, sessions=sessions, questions=runs[0],
                     successful=runs[1], failed=runs[2], thumbs_up=fb[0], thumbs_down=fb[1],
                     total_tokens=int(runs[3]), last_active=runs[4])


# --------------------------------------------------------------------------- health


@router.get("/health", response_model=HealthOut, tags=["health"])
def health(db: DB) -> HealthOut:
    s = get_settings()
    app_ok = domain_ok = False
    try:
        db.execute(select(1))
        app_ok = True
    except Exception:  # noqa: BLE001
        pass
    ds = get_datasource()
    try:
        domain_ok = ds.ping()
    except Exception:  # noqa: BLE001
        pass
    agents = [AgentModelOut(**a.model_dump()) for a in get_agent_llm().status()]
    problems = [f"{a.agent} ({a.provider}:{a.model}): {a.problem}" for a in agents if not a.ok]
    llm_ok = not problems
    return HealthOut(status="ok" if app_ok and domain_ok and llm_ok else "degraded", app_db=app_ok,
                     domain_db=domain_ok, domain_dialect=ds.display_name, llm=llm_ok, agents=agents,
                     models_missing=problems, schema_context_mode=s.schema_context_mode)
