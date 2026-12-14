from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import Settings
from app.datasources.base import DataSourceClient
from app.llm.base import AgentLLM
from app.schemas.agents import ChartSpec, InsightReport, QueryResult
from app.services.metadata import SchemaContextProvider
from app.services.tracker import RunTracker


class HistoryTurn(BaseModel):
    """A previous exchange in the same chat, used to resolve follow-up questions."""

    question: str
    sql: str | None = None
    answer: str | None = None
    rows: list[dict[str, Any]] = Field(default_factory=list)  # result preview, for questions about this answer
    row_count: int | None = None
    chart: dict[str, Any] | None = None


class SQLAttempt(BaseModel):
    sql: str
    error: str
    stage: Literal["validation", "execution"]


class AgentState(BaseModel):
    """Shared state that flows through the LangGraph graph."""

    run_id: str
    question: str
    history: list[HistoryTurn] = Field(default_factory=list)

    # router
    intent: str | None = None
    standalone_question: str | None = None
    reply: str | None = None

    # schema context (phase 1: full, phase 2: Graph RAG)
    schema_mode: str | None = None
    schema_context: str | None = None
    allowed_tables: list[str] = Field(default_factory=list)

    # SQL agent loop
    attempts: int = 0
    candidate_sql: str | None = None
    sql_reasoning: str | None = None
    validated_sql: str | None = None
    error: str | None = None
    error_stage: Literal["llm", "validation", "execution"] | None = None
    failed_attempts: list[SQLAttempt] = Field(default_factory=list)

    # results
    result: QueryResult | None = None
    chart: ChartSpec | None = None
    insights: InsightReport | None = None

    # final
    status: str = "running"
    answer_text: str | None = None


@dataclass
class AgentDeps:
    """Dependencies handed to every node through `config["configurable"]["deps"]`."""

    llm: AgentLLM  # model clients, routed per agent (factory: app.llm)
    datasource: DataSourceClient  # where generated SQL runs (factory: app.datasources)
    tracker: RunTracker
    schema_provider: SchemaContextProvider
    settings: Settings
    extra: dict[str, Any] | None = None
