"""Request/response models for the HTTP API."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.db.models import ChangeRequest
from app.schemas.agents import ChartSpec, ColumnInfo, InsightReport
from app.services.metadata import load_catalog


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- users ----------


MIN_PASSWORD = 8
RoleName = Literal["viewer", "editor", "admin"]


# Stored in lower case, so "Ana" and "ana" are one account.
Username = Annotated[str, Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$"), AfterValidator(str.lower)]


class Credentials(BaseModel):
    username: Username
    password: str = Field(min_length=1, max_length=128)


class SignupRequest(Credentials):
    password: str = Field(min_length=MIN_PASSWORD, max_length=128)
    display_name: str | None = Field(default=None, max_length=128)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=MIN_PASSWORD, max_length=128)


class RoleUpdate(BaseModel):
    role: RoleName


class EmployeeIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    username: Username
    role: RoleName = "viewer"


class PersonOut(BaseModel):
    """One row of the People page: someone on the employee list, someone with an account, or both."""

    user_id: uuid.UUID | None  # null: has not signed up yet
    employee_id: uuid.UUID | None  # null: not on the employee list
    name: str | None
    username: str
    role: RoleName
    last_seen_at: datetime | None


class UserOut(ORMModel):
    id: uuid.UUID
    username: str
    display_name: str | None
    role: RoleName
    created_at: datetime
    last_seen_at: datetime | None = None


class AuthOut(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut


# ---------- data changes ----------


def _table_columns(c: ChangeRequest) -> list[str]:
    known = next(([col.name for col in t.columns] for t in load_catalog().tables if t.name == c.target_table), [])
    present = {k for r in [*c.before_rows, *c.after_rows] for k in r}
    return [k for k in known if k in present] + sorted(present - set(known))


class ChangeOut(BaseModel):
    """A change request as shown in lists and in the chat."""

    id: uuid.UUID
    request_text: str
    explanation: str | None
    operation: str
    target_table: str
    columns: list[str]  # table order (JSON columns do not keep it)
    sql: str
    revision: int
    edited: bool  # a reviewer changed the SQL the agent wrote
    affected_rows: int
    before_rows: list[dict[str, Any]]
    after_rows: list[dict[str, Any]]
    status: str
    error: str | None
    requested_by: uuid.UUID
    requested_by_name: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_change(cls, c: ChangeRequest) -> Self:
        return cls(
            id=c.id, request_text=c.request_text, explanation=c.explanation, operation=c.operation,
            target_table=c.target_table, columns=_table_columns(c),
            sql=c.sql, revision=c.revision, edited=c.sql != c.original_sql,
            affected_rows=c.affected_rows, before_rows=c.before_rows, after_rows=c.after_rows, status=c.status,
            error=c.error, requested_by=c.requested_by, requested_by_name=c.requester.label,
            created_at=c.created_at, updated_at=c.updated_at)


class ChangeEventOut(BaseModel):
    actor: str
    action: str
    note: str | None
    sql: str | None
    created_at: datetime


class ChangeDetail(ChangeOut):
    original_sql: str
    events: list[ChangeEventOut]
    approval_blocked: str | None = None  # why the current user may not approve it

    @classmethod
    def from_change(cls, c: ChangeRequest, approval_blocked: str | None = None) -> Self:
        return cls(**ChangeOut.from_change(c).model_dump(), original_sql=c.original_sql,
                   approval_blocked=approval_blocked,
                   events=[ChangeEventOut(actor=e.actor.label, action=e.action, note=e.note, sql=e.sql,
                                          created_at=e.created_at) for e in c.events])


class ChangeEdit(BaseModel):
    sql: str = Field(min_length=1, max_length=20_000)
    revision: int


class ReviewNote(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class ApproveIn(ReviewNote):
    revision: int = Field(description="The version you reviewed. Refused if the request has changed since.")


# ---------- sessions & messages ----------


class SessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class SessionUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class SessionOut(ORMModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime
    questions: int = 0


class PastAnswer(BaseModel):
    """An earlier answer of the same user, found by the memory search."""

    run_id: uuid.UUID
    session_id: uuid.UUID
    session_title: str
    question: str
    answer: str
    asked_at: datetime
    ask_again: str | None = None  # None: a follow-up that makes no sense on its own


class PastSearch(BaseModel):
    message: str
    answers: list[PastAnswer]


class FeedbackOut(ORMModel):
    rating: int
    category: str | None
    comment: str | None
    updated_at: datetime


class RunResult(BaseModel):
    """Everything the UI needs to render an assistant answer."""

    run_id: uuid.UUID
    status: str
    intent: str | None = None
    sql: str | None = None
    columns: list[ColumnInfo] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int | None = None
    chart: ChartSpec | None = None
    insights: InsightReport | None = None
    error: str | None = None
    latency_ms: int | None = None
    sql_attempts: int = 0
    feedback: FeedbackOut | None = None
    change: ChangeOut | None = None
    past_answers: list[PastAnswer] = Field(default_factory=list)


class MessageOut(ORMModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    result: RunResult | None = None


class SessionDetail(SessionOut):
    messages: list[MessageOut]


# ---------- chat ----------


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    session_id: uuid.UUID | None = Field(default=None, description="Omit to start a new chat session.")


class ChatResponse(BaseModel):
    session_id: uuid.UUID
    session_title: str
    user_message_id: uuid.UUID
    assistant_message: MessageOut


class StreamEvent(BaseModel):
    """One Server-Sent Event sent by /api/chat/stream."""

    type: Literal["session", "progress", "final", "error"]
    node: str | None = None
    label: str | None = None
    data: dict[str, Any] | None = None


# ---------- runs / trace ----------


class AgentStepOut(ORMModel):
    id: uuid.UUID
    step_order: int
    node: str
    agent: str
    model: str | None
    status: str
    attempt: int | None
    input: dict[str, Any] | None
    output: dict[str, Any] | None
    error: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: int
    created_at: datetime


class RunDetail(ORMModel):
    id: uuid.UUID
    session_id: uuid.UUID
    question: str
    status: str
    intent: str | None
    schema_context_mode: str | None
    schema_context_chars: int | None
    final_sql: str | None
    sql_attempts: int
    row_count: int | None
    error: str | None
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int | None
    started_at: datetime
    finished_at: datetime | None
    steps: list[AgentStepOut]


# ---------- feedback ----------


class FeedbackIn(BaseModel):
    rating: Literal[1, -1]
    category: Literal["wrong_sql", "wrong_chart", "bad_insight", "slow", "other"] | None = None
    comment: str | None = Field(default=None, max_length=2000)


# ---------- analytics ----------


class AgentStats(BaseModel):
    agent: str
    node: str
    model: str | None
    calls: int
    error_rate: float
    avg_latency_ms: float
    p95_latency_ms: float | None
    avg_prompt_tokens: float | None
    avg_completion_tokens: float | None


class OverviewStats(BaseModel):
    users: int
    sessions: int
    runs: int
    success_rate: float
    avg_latency_ms: float | None
    avg_sql_attempts: float | None
    first_try_sql_success_rate: float | None
    feedback_count: int
    thumbs_up_rate: float | None
    total_prompt_tokens: int
    total_completion_tokens: int


class UserStats(BaseModel):
    user_id: uuid.UUID
    sessions: int
    questions: int
    successful: int
    failed: int
    thumbs_up: int
    thumbs_down: int
    total_tokens: int
    last_active: datetime | None


class AgentModelOut(BaseModel):
    agent: str
    provider: str
    model: str
    ok: bool
    problem: str | None = None


class DatasetOut(BaseModel):
    """What the connected database is about, for the start page."""

    starter_questions: list[str]
    change_example: str | None


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    app_db: bool
    domain_db: bool
    domain_dialect: str
    llm: bool
    agents: list[AgentModelOut] = Field(default_factory=list)
    models_missing: list[str] = Field(default_factory=list, description="Human-readable LLM setup problems")
    data_as_of: date | None = Field(default=None, description="Day that relative dates count from; null = today")
    changes_enabled: bool = False
    schema_context_mode: str
