"""Data changes: static checks, routing by role, clarifying questions (no database or LLM needed)."""

import datetime as dt

import pytest

from app.config import Settings
from app.datasources.change_writer import ChangeError, ChangePreview
from app.graph.builder import build_graph
from app.graph.state import AgentDeps, AgentState, HistoryTurn
from app.schemas.agents import (
    ChangeGeneration,
    ChartSpec,
    InsightDraft,
    IntentDecision,
    SQLGeneration,
)
from app.services.metadata import FullSchemaProvider
from app.services.sql_validator import validate_change, validate_sql, values_not_from_user
from tests.test_graph import RESULT, FakeDataSource, FakeLLM, MemoryTracker

TABLES = {"customers", "invoices", "suppliers"}
KEYS = {"customers": "customer_id"}


def plan(sql):
    return validate_change(sql, allowed_tables=TABLES, schema="supply_chain", primary_keys=KEYS)


@pytest.mark.parametrize("sql", [
    "UPDATE customers SET credit_limit = 5 WHERE customer_id = 1",
    "UPDATE supply_chain.customers c SET credit_limit = c.credit_limit * 2 WHERE LOWER(c.customer_name) = 'x'",
    "DELETE FROM invoices WHERE customer_id = (SELECT customer_id FROM customers WHERE customer_name = 'x')",
    "INSERT INTO suppliers (supplier_id, supplier_name) VALUES ((SELECT MAX(supplier_id) + 1 FROM suppliers), 'x')",
])
def test_simple_changes_accepted(sql):
    p, error = plan(sql)
    assert p is not None, error


@pytest.mark.parametrize("sql", [
    "UPDATE customers SET credit_limit = 5",
    "DELETE FROM customers",
    "DROP TABLE customers",
    "TRUNCATE customers",
    "SELECT * FROM customers",
    "ALTER TABLE customers ADD COLUMN x INT",
    "UPDATE customers SET customer_id = 9 WHERE customer_id = 1",
    "UPDATE customers SET (customer_id, city) = (9, 'x') WHERE customer_id = 1",
    "UPDATE customers SET credit_limit = 1 WHERE customer_id = 1; DELETE FROM customers WHERE customer_id = 2",
    "WITH d AS (DELETE FROM invoices WHERE invoice_id = 1 RETURNING *) UPDATE customers SET city = 'x' WHERE TRUE",
    "UPDATE customers SET city = 'x' FROM invoices WHERE customers.customer_id = invoices.customer_id",
    "DELETE FROM customers USING invoices WHERE customers.customer_id = invoices.customer_id",
    "UPDATE app.users SET role = 'admin' WHERE username = 'me'",
    "UPDATE pg_authid SET rolsuper = true WHERE rolname = 'x'",
    "UPDATE customers SET city = pg_read_file('/etc/passwd') WHERE customer_id = 1",
    "UPDATE customers SET city = (SELECT usename FROM pg_user LIMIT 1) WHERE customer_id = 1",
    "INSERT INTO suppliers VALUES (1, 'x')",
    "INSERT INTO suppliers (supplier_id) VALUES (1) ON CONFLICT (supplier_id) DO UPDATE SET supplier_name = 'x'",
    "UPDATE customers SET city = 'x' WHERE customer_id = 1 RETURNING *",
])
def test_unsafe_changes_rejected(sql):
    p, error = plan(sql)
    assert p is None and error


@pytest.mark.parametrize("sql", [
    "SELECT * FROM pg_user, (WITH pg_user AS (SELECT 1) SELECT * FROM pg_user) q, invoices",
    "WITH pg_user AS (SELECT * FROM pg_user) SELECT * FROM pg_user, invoices",
    "SELECT table_to_xml('app.users', true, true, '') FROM invoices",
    "SELECT version() FROM invoices",
    "SELECT * FROM invoices FOR UPDATE",
    "SELECT * FROM otherdb.supply_chain.invoices",
    "WITH d AS (DELETE FROM invoices WHERE invoice_id = 1 RETURNING *) SELECT * FROM d",
])
def test_checker_gaps_closed(sql):
    assert not validate_sql(sql, allowed_tables=TABLES, schema="supply_chain", max_rows=100).ok


@pytest.mark.parametrize("limit", ["LIMIT 50000000", "LIMIT ALL", "LIMIT 10 * 1000", "FETCH FIRST 90000 ROWS ONLY"])
def test_large_limits_are_capped(limit):
    out = validate_sql(f"SELECT city FROM customers {limit}", allowed_tables=TABLES, schema=None, max_rows=100)
    assert out.ok and out.sql.endswith("LIMIT 101")


def test_relative_dates_count_from_the_data():
    out = validate_sql("SELECT COUNT(*) FROM invoices WHERE invoice_date >= DATE_TRUNC('month', CURRENT_DATE) "
                       "AND invoice_date <= NOW()", allowed_tables=TABLES, schema=None, max_rows=100,
                       as_of=dt.date(2026, 11, 30))
    assert out.sql.count("2026-11-30") == 2 and "CURRENT" not in out.sql


# --------------------------------------------------------------------------- agent graph


class FakeWriter:
    def __init__(self, error=None):
        self.error, self.previews = error, 0

    def preview(self, plan, primary_key):
        self.previews += 1
        if self.error:
            raise self.error
        return ChangePreview(before=[{"customer_id": 1, "credit_limit": 1}],
                             after=[{"customer_id": 1, "credit_limit": 5}])


def ask(outputs, *, question="Set the credit limit of customer 1 to 5", role="editor", writer=None, history=()):
    llm, tracker = FakeLLM(outputs), MemoryTracker()
    deps = AgentDeps(llm=llm, datasource=FakeDataSource(lambda sql: RESULT), tracker=tracker,
                     schema_provider=FullSchemaProvider(), settings=Settings(max_sql_attempts=2),
                     user_role=role, change_writer=writer)
    final = build_graph().invoke(AgentState(run_id="r", question=question, history=list(history)),
                                 config={"configurable": {"deps": deps}})
    return final, tracker, llm


CHANGE = IntentDecision(intent="data_change", standalone_question="Set the credit limit of customer 1 to 5")
GOOD = ChangeGeneration(explanation="Raise the limit",
                        sql="UPDATE customers SET credit_limit = 5 WHERE customer_id = 1")


def test_editor_gets_a_proposal_not_a_change():
    writer = FakeWriter()
    final, tracker, _ = ask({IntentDecision: [CHANGE], ChangeGeneration: [GOOD]}, writer=writer)
    assert final["status"] == "pending_change" and final["change"].affected_rows == 1
    assert "Nothing has changed yet" in final["answer_text"]
    assert not hasattr(writer, "apply")  # the graph only ever previews
    assert [s.node for s in tracker.steps] == ["router", "load_schema_context", "change_agent", "preview_change",
                                               "finalize"]


@pytest.mark.parametrize(("role", "writer"), [("viewer", FakeWriter()), ("admin", None)])
def test_change_refused_without_role_or_write_connection(role, writer):
    final, _, llm = ask({IntentDecision: [CHANGE]}, role=role, writer=writer)
    assert final["status"] == "answered" and final.get("change") is None
    assert [c[0] for c in llm.calls] == ["IntentDecision"]


def test_unsafe_change_is_retried_with_the_reason():
    bad = ChangeGeneration(sql="UPDATE customers SET credit_limit = 5")
    final, _, llm = ask({IntentDecision: [CHANGE], ChangeGeneration: [bad, GOOD]}, writer=FakeWriter())
    assert final["status"] == "pending_change"
    assert "needs a WHERE clause" in llm.calls[-1][1]


def test_no_matching_rows_is_not_retried():
    writer = FakeWriter(ChangeError("No rows match"))
    final, _, _ = ask({IntentDecision: [CHANGE], ChangeGeneration: [GOOD]}, writer=writer)
    assert final["status"] == "failed" and "No rows match" in final["answer_text"] and writer.previews == 1


def test_missing_value_asks_the_user():
    gen = ChangeGeneration(missing_details="What should the new credit limit be?")
    final, _, _ = ask({IntentDecision: [CHANGE], ChangeGeneration: [gen]}, writer=FakeWriter())
    assert final["status"] == "clarification" and final["answer_text"] == "What should the new credit limit be?"


def test_unclear_question_asks_back_but_never_twice():
    unclear = IntentDecision(intent="needs_clarification", reply="Performance of what?")
    final, _, _ = ask({IntentDecision: [unclear]}, question="show performance")
    assert final["status"] == "clarification" and final["answer_text"] == "Performance of what?"

    asked = HistoryTurn(question="show performance", answer="Performance of what?", asked_clarification=True)
    final, _, llm = ask({
        IntentDecision: [unclear],
        SQLGeneration: [SQLGeneration(reasoning="", sql="SELECT carrier FROM shipments")],
        ChartSpec: [ChartSpec(chart_type="table", title="t")], InsightDraft: [InsightDraft(summary="ok")],
    }, question="carriers", history=[asked])
    assert final["status"] == "success"
    assert "Assistant asked back: Performance of what?" in llm.calls[0][1]


def test_changing_the_question_is_not_changing_the_data():
    final, _, _ = ask({
        IntentDecision: [IntentDecision(intent="data_change", standalone_question="remove cancelled invoices")],
        SQLGeneration: [SQLGeneration(reasoning="", sql="SELECT carrier FROM shipments")],
        ChartSpec: [ChartSpec(chart_type="table", title="t")], InsightDraft: [InsightDraft(summary="ok")],
    }, question="now remove cancelled invoices and show by region", writer=FakeWriter())
    assert final["status"] == "success" and final.get("change") is None


@pytest.mark.parametrize("q", ["show me the performance", "How are we doing?", "give me the latest numbers", "status"])
def test_vague_message_asks_back_even_if_the_model_does_not(q):
    final, _, _ = ask({IntentDecision: [IntentDecision(intent="data_question")]}, question=q)
    assert final["status"] == "clarification" and "Which part" in final["answer_text"]


def test_short_answer_keeps_its_question():
    asked = HistoryTurn(question="Set the credit limit of customer 1", answer="To what value?",
                        asked_clarification=True)
    _, _, llm = ask({IntentDecision: [IntentDecision(intent="data_change")], ChangeGeneration: [GOOD]},
                    question="5", history=[asked], writer=FakeWriter())
    assert "Set the credit limit of customer 1 (To what value? 5)" in llm.calls[-1][1]


@pytest.mark.parametrize(("said", "sql"), [
    ("set the credit limit of customer 5 to 60,000", "UPDATE t SET credit_limit = 60000 WHERE customer_id = 5"),
    ("credit limit of customer 5 to 60k", "UPDATE t SET credit_limit = 60000 WHERE customer_id = 5"),
    ("raise prices of brand Acme by 10%", "UPDATE t SET price = price * 1.10 WHERE LOWER(brand) = LOWER('acme')"),
    ("cancel invoice 7", "UPDATE t SET status = 'Cancelled' WHERE invoice_id = 7"),
    ("deactivate supplier 3", "UPDATE t SET is_active = FALSE WHERE supplier_id = 3"),
    ("invoice 7 was paid on Dec 5", "UPDATE t SET paid_date = '2026-12-05' WHERE invoice_id = 7"),
    ("add supplier Zed from India",
     "INSERT INTO t (id, name, country) VALUES ((SELECT MAX(id) + 1 FROM t), 'Zed', 'India')"),
])
def test_values_from_the_user_are_accepted(said, sql):
    assert values_not_from_user(sql, said) == []


@pytest.mark.parametrize(("said", "sql", "missing"), [
    ("set the credit limit of customer 5", "UPDATE t SET credit_limit = 10000 WHERE customer_id = 5",
     ["credit_limit"]),
    ("delete that supplier", "DELETE FROM t WHERE supplier_id = 12", [""]),
    ("add supplier Zed", "INSERT INTO t (name, country) VALUES ('Zed', 'USA')", ["country"]),
])
def test_invented_values_are_caught(said, sql, missing):
    assert values_not_from_user(sql, said) == missing


def test_invented_value_becomes_a_question():
    writer = FakeWriter()
    made_up = ChangeGeneration(sql="UPDATE customers SET credit_limit = 10000 WHERE customer_id = 1")
    final, _, _ = ask({IntentDecision: [CHANGE], ChangeGeneration: [made_up]},
                      question="Set the credit limit of customer 1", writer=writer)
    assert final["status"] == "clarification" and final["answer_text"] == "What should the credit limit be?"
    assert writer.previews == 0 and final.get("change") is None
