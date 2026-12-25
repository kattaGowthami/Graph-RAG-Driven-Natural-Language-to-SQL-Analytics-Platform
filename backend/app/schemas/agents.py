"""Pydantic models for agent outputs. LLM outputs are constrained to these schemas (Ollama structured output)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------- LLM output schemas ----------


class IntentDecision(BaseModel):
    """Router agent output."""

    intent: Literal["data_question", "about_previous_result", "data_change", "needs_clarification", "small_talk",
                    "out_of_scope"] = Field(
        description="data_question: needs data from the supply chain database (also follow-ups that change the "
        "query, e.g. 'now by region', 'only 2025'). "
        "about_previous_result: a question about the previous answer itself that needs no new data: explain the "
        "chart, table, SQL or a number in it, why a value is high or low, what a column means. "
        "data_change: an instruction to add, update or delete records in the database. "
        "needs_clarification: a data question that cannot be answered without knowing what the user means. "
        "small_talk: greetings, thanks, questions about what you can do. "
        "out_of_scope: anything else (general knowledge, coding help, etc.)."
    )
    reply: str = Field(
        default="",
        description="For small_talk or out_of_scope: a short friendly reply. For needs_clarification: ONE short "
        "question to the user, with the 2-3 likely options. Empty for data_question and data_change.",
    )
    standalone_question: str = Field(
        default="",
        description="For data_question or data_change: the message rewritten so it is understandable without the "
        "chat history.",
    )


class SQLGeneration(BaseModel):
    """SQL agent output."""

    reasoning: str = Field(description="Brief plan: which tables, joins, filters and aggregations are needed.")
    sql: str = Field(description="One PostgreSQL SELECT statement. No comments, no trailing semicolon required.")
    tables_used: list[str] = Field(default_factory=list, description="Tables referenced by the query.")


class ChangeGeneration(BaseModel):
    """Change agent output: a proposed data change, or a question when details are missing."""

    missing_details: str = Field(
        default="",
        description="If the user did not say WHICH record to change or WHAT the new value is: one short question "
        "asking for exactly that. Empty when the instruction is complete.")
    explanation: str = Field(default="", description="One plain sentence: what will change, for the reviewer.")
    sql: str = Field(default="", description="One INSERT, UPDATE or DELETE statement. Empty if details are missing.")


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


class InsightDraft(BaseModel):
    """What the insight agent (LLM) writes."""

    summary: str = Field(description="1-2 sentences that directly answer the question, with the key number(s).")
    key_findings: list[str] = Field(
        default_factory=list, description="2-4 short bullets, each one fact with its number: comparison, share, "
        "trend or outlier.")
    recommendations: list[str] = Field(
        default_factory=list, description="1-2 bullets: why it matters for the business, or what to check next.")
    follow_up_questions: list[str] = Field(
        default_factory=list, description="3 natural follow-up questions the user could ask next."
    )


class InsightReport(InsightDraft):
    """The explanation shown to the user: the LLM's draft plus checks done in code."""

    assumptions: list[str] = Field(default_factory=list, description="What the answer assumed, read from the SQL.")
    facts: list[str] = Field(default_factory=list, description="Numbers computed in Python from the result.")
    numbers_checked: int = 0  # numbers in the text compared with the data
    unverified_numbers: list[str] = Field(default_factory=list)  # numbers that matched nothing in the data


class FollowUpAnswer(BaseModel):
    """Answer to a question about the previous result (no new query)."""

    answer: str = Field(description="2-5 sentences answering the question from the previous result.")
    follow_up_questions: list[str] = Field(default_factory=list, description="Up to 3 next questions.")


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


class ChangeProposal(BaseModel):
    """A checked and previewed data change, ready to be sent for approval."""

    operation: str
    table: str
    sql: str
    explanation: str
    affected_rows: int
    before_rows: list[dict[str, Any]]
    after_rows: list[dict[str, Any]]


class LLMUsage(BaseModel):
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
