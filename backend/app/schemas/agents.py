"""Pydantic models for agent outputs. LLM outputs are constrained to these schemas (Ollama structured output)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------- LLM output schemas ----------


class IntentDecision(BaseModel):
    """Router agent output."""

    intent: Literal["data_question", "small_talk", "out_of_scope"] = Field(
        description="data_question: needs data from the supply chain database (also follow-ups to earlier questions). "
        "small_talk: greetings, thanks, questions about what you can do. "
        "out_of_scope: anything else (general knowledge, coding help, etc.)."
    )
    reply: str = Field(
        default="",
        description="For small_talk or out_of_scope: a short friendly reply. Empty for data_question.",
    )
    standalone_question: str = Field(
        default="",
        description="For data_question: the question rewritten so it is understandable without the chat history.",
    )


class SQLGeneration(BaseModel):
    """SQL agent output."""

    reasoning: str = Field(description="Brief plan: which tables, joins, filters and aggregations are needed.")
    sql: str = Field(description="One PostgreSQL SELECT statement. No comments, no trailing semicolon required.")
    tables_used: list[str] = Field(default_factory=list, description="Tables referenced by the query.")


ChartType = Literal["bar", "horizontal_bar", "line", "area", "pie", "scatter", "kpi", "table"]


class ChartSpec(BaseModel):
    """Chart agent output, rendered by the frontend with Recharts."""

    chart_type: ChartType = Field(
        description="bar: compare categories; horizontal_bar: many/long category names; line/area: trend over "
        "time; pie: share of a whole with <= 7 slices; scatter: two numeric measures; kpi: a single number; "
        "table: when no chart fits."
    )
    title: str = Field(description="Short chart title.")
    x_field: str | None = Field(default=None, description="Column for the x axis / categories / pie labels.")
    y_fields: list[str] = Field(default_factory=list, description="Numeric column(s) to plot.")
    series_field: str | None = Field(
        default=None, description="Optional column to split into multiple series (long format data)."
    )
    reasoning: str = Field(default="", description="One sentence on why this chart fits.")


class InsightReport(BaseModel):
    """Insight agent output."""

    summary: str = Field(description="2-3 sentence direct answer to the user's question, citing key numbers.")
    key_findings: list[str] = Field(default_factory=list, description="3-5 bullet findings: trends, outliers.")
    recommendations: list[str] = Field(default_factory=list, description="0-3 actionable business suggestions.")
    follow_up_questions: list[str] = Field(
        default_factory=list, description="3 natural follow-up questions the user could ask next."
    )


# ---------- Non-LLM structures ----------


class ColumnInfo(BaseModel):
    name: str
    kind: Literal["number", "string", "date", "boolean"] = "string"


class QueryResult(BaseModel):
    columns: list[ColumnInfo]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool = False


class ValidationOutcome(BaseModel):
    ok: bool
    sql: str | None = None  # normalized SQL (with LIMIT added if needed)
    error: str | None = None
    tables: list[str] = Field(default_factory=list)


class LLMUsage(BaseModel):
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
