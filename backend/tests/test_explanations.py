"""Explanation quality: facts engine, number verification, assumptions, questions about the previous answer."""

from __future__ import annotations

from app.graph.state import HistoryTurn
from app.schemas.agents import ChartSpec, ColumnInfo, FollowUpAnswer, InsightDraft, IntentDecision, QueryResult
from app.services.assumptions import sql_assumptions
from app.services.facts import compute_facts
from app.services.metadata import load_catalog
from app.services.number_verification import check_numbers, extract_numbers
from tests.test_graph import RESULT, FakeDataSource, FakeLLM, MemoryTracker, intent, run

CARRIERS = QueryResult(
    columns=[ColumnInfo(name="carrier", kind="string"), ColumnInfo(name="shipments", kind="number")],
    rows=[{"carrier": c, "shipments": n} for c, n in
          [("SwiftFreight", 4000), ("OceanLink", 3000), ("RapidRoute", 2000), ("PrimeHaul", 1000), ("SkyCargo", 1000)]],
    row_count=5,
)
MONTHS = QueryResult(
    columns=[ColumnInfo(name="month", kind="date"), ColumnInfo(name="revenue", kind="number")],
    rows=[{"month": "2026-01-01", "revenue": 100.0}, {"month": "2026-02-01", "revenue": 150.0},
          {"month": "2026-03-01", "revenue": 120.0}],
    row_count=3,
)


def test_facts_compute_shares_and_extremes():
    f = compute_facts(CARRIERS)
    text = f.render()
    assert "highest is SwiftFreight" in text and "lowest is" in text
    assert "SwiftFreight alone is 36.4% of it" in text  # 4000 / 11000
    assert "top 3 make up 81.8%" in text


def test_facts_compute_trend_for_time_series():
    text = compute_facts(MONTHS).render()
    assert "change of +20.0%" in text  # 100 -> 120
    assert "biggest rise is into 2026-02-01" in text and "+50.0%" in text
    assert "biggest drop is into 2026-03-01" in text


def test_number_check_catches_wrong_magnitude():
    allowed = [24866821.22, 0.688]
    assert check_numbers("Revenue reached $24.9M; 68.8% on time.", allowed).ok
    bad = check_numbers("Revenue reached $2.4M.", allowed)
    assert bad.unverified == ["$2.4M"]
    assert check_numbers("Top 3 carriers in 2026", []).ok  # small counts and years are fine
    assert [v for _, v, _ in extract_numbers("1,234.5 and 2K")] == [1234.5, 2000.0]


def test_assumptions_read_from_sql():
    sql = ("SELECT c.segment, SUM(i.total_amount) AS overdue FROM invoices i JOIN customers c "
           "ON i.customer_id = c.customer_id WHERE i.status IN ('Overdue', 'Partially Paid') "
           "AND i.due_date < CURRENT_DATE GROUP BY c.segment")
    out = sql_assumptions(sql, load_catalog(), "How much money is overdue by segment?")
    assert "Data from: customers, invoices." in out
    assert "'overdue' = sum of total amount." in out
    assert any("status is one of 'Overdue', 'Partially Paid'" in a and "due date is before CURRENT_DATE" in a
               for a in out)
    assert any(a.startswith("'Overdue Invoice' means") for a in out)


def _sql_ok():
    from app.schemas.agents import SQLGeneration

    return SQLGeneration(reasoning="x", sql="SELECT carrier, 1 AS on_time_pct FROM shipments GROUP BY carrier")


def test_insight_numbers_are_verified_with_one_retry():
    llm = FakeLLM({
        IntentDecision: [intent()],
        type(_sql_ok()): [_sql_ok()],
        ChartSpec: [ChartSpec(chart_type="bar", title="OTD", x_field="carrier", y_fields=["on_time_pct"])],
        InsightDraft: [InsightDraft(summary="RapidRoute is lowest at 7.01%."),  # invented number
                       InsightDraft(summary="RapidRoute is lowest at 70.1%.")],
    })
    final, tracker = run(llm, lambda sql: RESULT)
    report = final["insights"]
    assert report.summary == "RapidRoute is lowest at 70.1%."
    assert report.unverified_numbers == [] and report.numbers_checked == 1
    assert report.assumptions and report.facts
    retry_prompt = [u for name, u in llm.calls if name == "InsightDraft"][1]
    assert "not in FACTS or DATA: 7.01%" in retry_prompt


def test_unverified_numbers_are_flagged_after_retry():
    bad = InsightDraft(summary="RapidRoute is lowest at 12.3%.")
    llm = FakeLLM({
        IntentDecision: [intent()],
        type(_sql_ok()): [_sql_ok()],
        ChartSpec: [ChartSpec(chart_type="bar", title="OTD", x_field="carrier", y_fields=["on_time_pct"])],
        InsightDraft: [bad, bad],
    })
    final, _ = run(llm, lambda sql: RESULT)
    assert final["insights"].unverified_numbers == ["12.3%"]


def test_question_about_previous_answer_does_not_query():
    from app.config import Settings
    from app.graph.builder import build_graph
    from app.graph.state import AgentDeps, AgentState
    from app.services.metadata import FullSchemaProvider

    llm = FakeLLM({
        IntentDecision: [IntentDecision(intent="about_previous_result", standalone_question="")],
        FollowUpAnswer: [FollowUpAnswer(answer="RapidRoute is lowest: 70.1% versus 92.5% for SwiftFreight.")],
    })
    calls = []
    tracker = MemoryTracker()
    deps = AgentDeps(llm=llm, datasource=FakeDataSource(lambda sql: calls.append(sql)), tracker=tracker,
                     schema_provider=FullSchemaProvider(), settings=Settings())
    history = [HistoryTurn(question="On-time rate by carrier?", sql="SELECT ...", answer="...",
                           rows=RESULT.rows, row_count=2)]
    final = build_graph().invoke(AgentState(run_id=str(tracker.run_id), question="why is RapidRoute so low?",
                                            history=history), config={"configurable": {"deps": deps}})
    assert final["status"] == "answered"
    assert final["answer_text"].startswith("RapidRoute is lowest: 70.1%")
    assert calls == []  # no new SQL was run
    assert "Note" not in final["answer_text"]  # all numbers verified


def test_question_about_previous_without_history_queries_instead():
    llm = FakeLLM({
        IntentDecision: [IntentDecision(intent="about_previous_result", standalone_question="On-time rate?")],
        type(_sql_ok()): [_sql_ok()],
        ChartSpec: [ChartSpec(chart_type="bar", title="OTD", x_field="carrier", y_fields=["on_time_pct"])],
        InsightDraft: [InsightDraft(summary="RapidRoute is lowest at 70.1%.")],
    })
    final, _ = run(llm, lambda sql: RESULT)
    assert final["status"] == "success"
