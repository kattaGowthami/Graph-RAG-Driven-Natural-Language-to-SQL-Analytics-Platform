"""Usage, quality and per-agent model statistics."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import Float, case, cast, func, select

from app.api.dependencies import DB, CurrentUser
from app.db.models import AgentStep, ChatSession, Feedback, QueryRun, User
from app.schemas.api import AgentStats, OverviewStats, UserStats

router = APIRouter(prefix="/api")
GOOD_STATUSES = ("success", "answered", "clarification", "pending_change")


def _f(x: object) -> float | None:
    return round(float(x), 4) if x is not None else None


@router.get("/analytics/overview", response_model=OverviewStats, tags=["analytics"])
def analytics_overview(db: DB, user: CurrentUser) -> OverviewStats:
    data_runs = QueryRun.intent == "data_question"
    row = db.execute(select(
        func.count(QueryRun.id),
        func.avg(case((QueryRun.status.in_(GOOD_STATUSES), 1.0), else_=0.0)),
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
        func.count(case((QueryRun.status.in_(GOOD_STATUSES), 1))),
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
