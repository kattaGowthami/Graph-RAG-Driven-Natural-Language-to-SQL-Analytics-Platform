"""Request/response models for the HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.agents import ChartSpec, ColumnInfo, InsightReport


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- users ----------


class LoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    display_name: str | None = Field(default=None, max_length=128)


class UserOut(ORMModel):
    id: uuid.UUID
    username: str
    display_name: str | None
    created_at: datetime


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
    username: str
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


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    app_db: bool
    domain_db: bool
    domain_dialect: str
    llm: bool
    agents: list[AgentModelOut] = Field(default_factory=list)
    models_missing: list[str] = Field(default_factory=list, description="Human-readable LLM setup problems")
    schema_context_mode: str
