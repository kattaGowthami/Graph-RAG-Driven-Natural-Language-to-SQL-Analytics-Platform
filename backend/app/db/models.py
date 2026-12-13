"""App database models (schema `app`).

Observability levels:
  user level    -> users, chat_sessions, messages, feedback
  process level -> query_runs   (one row per question that goes through the agent graph)
  model level   -> agent_steps  (one row per node / LLM call inside a run)
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

APP_SCHEMA = "app"
JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"schema": APP_SCHEMA}

    id: Mapped[uuid.UUID] = _uuid_pk()
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = _created()
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    sessions: Mapped[list[ChatSession]] = relationship(back_populates="user")


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    __table_args__ = {"schema": APP_SCHEMA}

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{APP_SCHEMA}.users.id"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New chat")
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    user: Mapped[User] = relationship(back_populates="sessions")
    messages: Mapped[list[Message]] = relationship(back_populates="session", order_by="Message.created_at")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = {"schema": APP_SCHEMA}

    id: Mapped[uuid.UUID] = _uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{APP_SCHEMA}.chat_sessions.id"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user | assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(f"{APP_SCHEMA}.query_runs.id"), index=True)
    created_at: Mapped[datetime] = _created()

    session: Mapped[ChatSession] = relationship(back_populates="messages")
    run: Mapped[QueryRun | None] = relationship(foreign_keys=[run_id])


class QueryRun(Base):
    """Process level: one execution of the agent graph for one user question."""

    __tablename__ = "query_runs"
    __table_args__ = {"schema": APP_SCHEMA}

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{APP_SCHEMA}.users.id"), index=True, nullable=False)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{APP_SCHEMA}.chat_sessions.id"), index=True, nullable=False
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # running | success | failed | answered (small talk)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    intent: Mapped[str | None] = mapped_column(String(32))
    schema_context_mode: Mapped[str | None] = mapped_column(String(16))
    schema_context_chars: Mapped[int | None] = mapped_column(Integer)
    final_sql: Mapped[str | None] = mapped_column(Text)
    sql_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    row_count: Mapped[int | None] = mapped_column(Integer)
    result_columns: Mapped[list[dict[str, Any]] | None] = mapped_column(JsonType)
    result_preview: Mapped[list[dict[str, Any]] | None] = mapped_column(JsonType)  # first N rows, for reopening chats
    chart_spec: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    insights: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    answer_text: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = _created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    steps: Mapped[list[AgentStep]] = relationship(back_populates="run", order_by="AgentStep.step_order")
    feedback: Mapped[list[Feedback]] = relationship(back_populates="run")


class AgentStep(Base):
    """Model level: one node execution (usually one LLM call) inside a run."""

    __tablename__ = "agent_steps"
    __table_args__ = {"schema": APP_SCHEMA}

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{APP_SCHEMA}.query_runs.id"), index=True, nullable=False)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    node: Mapped[str] = mapped_column(String(48), nullable=False)  # e.g. sql_agent, validate_sql
    agent: Mapped[str] = mapped_column(String(32), nullable=False)  # router|sql|chart|insight|system
    model: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # ok|error
    attempt: Mapped[int | None] = mapped_column(Integer)
    input: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    output: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    error: Mapped[str | None] = mapped_column(Text)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = _created()

    run: Mapped[QueryRun] = relationship(back_populates="steps")


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (UniqueConstraint("run_id", "user_id", name="uq_feedback_run_user"), {"schema": APP_SCHEMA})

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{APP_SCHEMA}.query_runs.id"), index=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{APP_SCHEMA}.users.id"), index=True, nullable=False)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1 = up, -1 = down
    category: Mapped[str | None] = mapped_column(String(32))  # wrong_sql | wrong_chart | bad_insight | other
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    run: Mapped[QueryRun] = relationship(back_populates="feedback")
