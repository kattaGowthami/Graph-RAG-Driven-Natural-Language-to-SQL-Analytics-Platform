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
    # Empty for accounts created before passwords existed: the first sign-in sets one.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="viewer", server_default="viewer")
    # Part of every login token: raising it signs the user out everywhere (password change or reset).
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    sessions: Mapped[list[ChatSession]] = relationship(back_populates="user")

    @property
    def label(self) -> str:
        """Who this is, for approvals and history. Always has the username: anyone can pick any display name."""
        name = self.display_name
        return f"{name} ({self.username})" if name and name.lower() != self.username else self.username


class Employee(Base):
    """Filled in by an admin before people sign up: the role each username gets when it creates an account."""

    __tablename__ = "employees"
    __table_args__ = {"schema": APP_SCHEMA}

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="viewer", server_default="viewer")
    created_at: Mapped[datetime] = _created()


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
    standalone_question: Mapped[str | None] = mapped_column(Text)  # a follow-up rewritten to make sense on its own
    recalled_run_ids: Mapped[list[str] | None] = mapped_column(JsonType)  # past answers shown for a memory question
    # running | success | failed | answered (small talk) | clarification | pending_change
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


class RunMemory(Base):
    """Search index of past answers: the meaning of one answered question as a vector."""

    __tablename__ = "run_memories"
    __table_args__ = {"schema": APP_SCHEMA}

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{APP_SCHEMA}.query_runs.id", ondelete="CASCADE"),
                                              primary_key=True)
    model: Mapped[str] = mapped_column(String(128), nullable=False)  # vectors of different models do not compare
    embedding: Mapped[list[float]] = mapped_column(JsonType, nullable=False)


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


class ChangeRequest(Base):
    """A proposed INSERT / UPDATE / DELETE on the business data. Nothing is applied until a reviewer approves it."""

    __tablename__ = "change_requests"
    __table_args__ = {"schema": APP_SCHEMA}

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(f"{APP_SCHEMA}.query_runs.id"), index=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{APP_SCHEMA}.users.id"), index=True, nullable=False)
    request_text: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str | None] = mapped_column(Text)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)  # insert | update | delete
    target_table: Mapped[str] = mapped_column(String(128), nullable=False)
    original_sql: Mapped[str] = mapped_column(Text, nullable=False)  # what the agent wrote
    sql: Mapped[str] = mapped_column(Text, nullable=False)  # current version (a reviewer may edit it)
    # Raised on every edit or refreshed preview. Approvals name the revision, so nobody approves something unseen.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    affected_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    before_rows: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, nullable=False)
    after_rows: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, nullable=False)
    # pending -> applying -> applied | failed ; pending -> rejected | cancelled
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    requester: Mapped[User] = relationship(foreign_keys=[requested_by])
    events: Mapped[list[ChangeEvent]] = relationship(back_populates="change", order_by="ChangeEvent.created_at")


class ChangeEvent(Base):
    """Audit log of a change request: who did what, when, and with which SQL. Rows are only ever added."""

    __tablename__ = "change_events"
    __table_args__ = {"schema": APP_SCHEMA}

    id: Mapped[uuid.UUID] = _uuid_pk()
    change_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{APP_SCHEMA}.change_requests.id"), index=True, nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(f"{APP_SCHEMA}.users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    sql: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False)

    change: Mapped[ChangeRequest] = relationship(back_populates="events")
    actor: Mapped[User] = relationship()
