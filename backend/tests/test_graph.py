"""End-to-end graph tests with a scripted fake LLM and a fake database (no Ollama/Postgres needed)."""

from __future__ import annotations

import uuid

from app.config import Settings
from app.datasources.base import DataSourceClient
from app.graph.builder import build_graph
from app.graph.state import AgentDeps, AgentState
from app.llm.base import LLMError
from app.schemas.agents import (
    ChartSpec,
    ColumnInfo,
    InsightReport,
    IntentDecision,
    LLMUsage,
    QueryResult,
    SQLGeneration,
)
from app.services.metadata import FullSchemaProvider
from app.services.tracker import RunTracker


class MemoryTracker(RunTracker):
    def __init__(self) -> None:
        super().__init__(uuid.uuid4())
        self.steps = []

    def _persist(self, step) -> None:
        self.steps.append(step)


class FakeLLM:
    """AgentLLM test double: returns queued outputs per schema; raises when the queue holds an exception."""

    def __init__(self, outputs: dict[type, list]) -> None:
        self.outputs = outputs
        self.calls: list[tuple[str, str]] = []
        self.systems: list[str] = []

    def describe(self, agent):
        return f"fake:{agent}"

    def invoke(self, *, agent, schema, system, user):
        self.calls.append((schema.__name__, user))
        self.systems.append(system)
        item = self.outputs[schema].pop(0)
        if isinstance(item, Exception):
            raise item
        return item, LLMUsage(model=self.describe(agent), prompt_tokens=100, completion_tokens=20, latency_ms=5)


class FakeDataSource(DataSourceClient):
    dialect = "postgres"
    display_name = "PostgreSQL"

    def __init__(self, execute) -> None:
        super().__init__(schema="supply_chain", max_rows=1000, timeout_ms=1000)
        self.execute = execute

    def run_readonly_query(self, sql):
        return self.execute(sql)

    def ping(self):
        return True


RESULT = QueryResult(
    columns=[ColumnInfo(name="carrier", kind="string"), ColumnInfo(name="on_time_pct", kind="number")],
    rows=[{"carrier": "RapidRoute", "on_time_pct": 70.1}, {"carrier": "SwiftFreight", "on_time_pct": 92.5}],
    row_count=2,
)


def run(llm, execute, max_attempts=3, datasource=None, schema_provider=None):
    tracker = MemoryTracker()
    deps = AgentDeps(llm=llm, datasource=datasource or FakeDataSource(execute), tracker=tracker,
                     schema_provider=schema_provider or FullSchemaProvider(),
                     settings=Settings(max_sql_attempts=max_attempts))
    final = build_graph().invoke(AgentState(run_id=str(tracker.run_id), question="On-time rate by carrier?"),
                                 config={"configurable": {"deps": deps}})
    return final, tracker


def intent(kind="data_question", reply=""):
    return IntentDecision(intent=kind, reply=reply, standalone_question="On-time delivery rate by carrier?")


def test_happy_path_runs_chart_and_insight():
    llm = FakeLLM({
        IntentDecision: [intent()],
        SQLGeneration: [SQLGeneration(reasoning="group shipments",
                                      sql="SELECT carrier, 1 AS on_time_pct FROM shipments GROUP BY carrier")],
        ChartSpec: [ChartSpec(chart_type="bar", title="OTD", x_field="carrier", y_fields=["on_time_pct"])],
        InsightReport: [InsightReport(summary="RapidRoute is the least reliable carrier at 70.1%.")],
    })
    final, tracker = run(llm, lambda sql: RESULT)
    assert final["status"] == "success"
    assert final["chart"].chart_type == "bar"
    assert "RapidRoute" in final["answer_text"]
    nodes = [s.node for s in tracker.steps]
    assert nodes[:5] == ["router", "load_schema_context", "sql_agent", "validate_sql", "execute_sql"]
    assert {"chart_agent", "insight_agent"} <= set(nodes) and nodes[-1] == "finalize"
    assert tracker.prompt_tokens == 400  # router + sql + chart + insight


def test_db_error_is_fed_back_and_fixed():
    calls = {"n": 0}

    def execute(sql):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError('column "ontime" does not exist')
        return RESULT

    llm = FakeLLM({
        IntentDecision: [intent()],
        SQLGeneration: [SQLGeneration(reasoning="", sql="SELECT ontime FROM shipments"),
                        SQLGeneration(reasoning="", sql="SELECT carrier, 1 AS on_time_pct FROM shipments")],
        ChartSpec: [ChartSpec(chart_type="bar", title="t", x_field="nope", y_fields=["nope"])],  # invalid -> heuristic
        InsightReport: [InsightReport(summary="ok")],
    })
    final, _ = run(llm, execute)
    assert final["status"] == "success" and final["attempts"] == 2
    retry_prompt = [u for s, u in llm.calls if s == "SQLGeneration"][1]
    assert 'column "ontime" does not exist' in retry_prompt
    assert final["chart"].x_field == "carrier"  # sanitized via heuristic


def test_validation_failures_exhaust_attempts():
    llm = FakeLLM({
        IntentDecision: [intent()],
        SQLGeneration: [SQLGeneration(reasoning="", sql="DROP TABLE invoices")] * 2,
    })
    final, _ = run(llm, lambda sql: RESULT, max_attempts=2)
    assert final["status"] == "failed" and final["attempts"] == 2
    assert "couldn't produce" in final["answer_text"]


def test_small_talk_skips_sql():
    llm = FakeLLM({IntentDecision: [intent("small_talk", "Hi! Ask me about revenue or shipments.")]})
    final, tracker = run(llm, lambda sql: RESULT)
    assert final["status"] == "answered"
    assert [s.node for s in tracker.steps] == ["router", "finalize"]


def test_llm_down_fails_gracefully():
    llm = FakeLLM({
        IntentDecision: [LLMError("Cannot reach Ollama")],
        SQLGeneration: [LLMError("Cannot reach Ollama")],
    })
    final, _ = run(llm, lambda sql: RESULT)
    assert final["status"] == "failed"
    assert "not available" in final["answer_text"]


def test_full_schema_context_contains_tables_and_glossary():
    ctx = FullSchemaProvider().get_context("anything")
    assert len(ctx.tables) == 8
    assert "TABLE shipments" in ctx.text and "On-Time Delivery Rate" in ctx.text
    assert "FK -> customers.customer_id" in ctx.text


def test_empty_result_skips_chart_and_insight_llm_calls():
    empty = QueryResult(columns=[ColumnInfo(name="carrier", kind="string")], rows=[], row_count=0)
    llm = FakeLLM({
        IntentDecision: [intent()],
        SQLGeneration: [SQLGeneration(reasoning="", sql="SELECT carrier FROM shipments WHERE 1 = 0")],
    })
    final, tracker = run(llm, lambda sql: empty)
    assert final["status"] == "success"
    assert final["chart"].chart_type == "table"
    assert "no rows" in final["insights"].summary
    assert [s for s, _ in llm.calls] == ["IntentDecision", "SQLGeneration"]  # no chart/insight model calls


def test_single_value_becomes_kpi_without_llm():
    one = QueryResult(columns=[ColumnInfo(name="total_revenue", kind="number")],
                      rows=[{"total_revenue": 123.4}], row_count=1)
    llm = FakeLLM({
        IntentDecision: [intent()],
        SQLGeneration: [SQLGeneration(reasoning="", sql="SELECT SUM(subtotal) AS total_revenue FROM invoices")],
        InsightReport: [InsightReport(summary="Total revenue is 123.4.")],
    })
    final, _ = run(llm, lambda sql: one)
    assert final["chart"].chart_type == "kpi" and final["chart"].y_fields == ["total_revenue"]
    assert "ChartSpec" not in [s for s, _ in llm.calls]
