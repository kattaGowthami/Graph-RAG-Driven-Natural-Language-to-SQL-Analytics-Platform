"""Model-client and database-client factories: provider routing, config checks, any-DB execution."""

from __future__ import annotations

import sqlite3

import pytest

from app.config import Settings
from app.datasources.factory import create_datasource
from app.datasources.sqlalchemy_source import (
    GenericDataSource,
    MySQLDataSource,
    PostgresDataSource,
    SQLiteDataSource,
    SQLServerDataSource,
)
from app.llm.base import LLMError
from app.llm.factory import PROVIDERS, AgentModelRouter, create_llm_client
from app.schemas.agents import ChartSpec, InsightDraft, IntentDecision, SQLGeneration
from app.services.sql_validator import validate_sql
from tests.test_graph import FakeLLM, run

# ---------------------------------------------------------------- model clients


def settings(**kw) -> Settings:
    base = dict(openai_api_key=None, gemini_api_key=None, anthropic_api_key=None, groq_api_key=None,
                openrouter_api_key=None, openai_compatible_base_url=None)
    return Settings(_env_file=None, **{**base, **kw})


def test_all_providers_registered():
    assert set(PROVIDERS) == {"ollama", "openai", "gemini", "anthropic", "groq", "openrouter", "openai_compatible"}


@pytest.mark.parametrize("provider", ["openai", "gemini", "anthropic", "groq", "openrouter"])
def test_missing_key_gives_clear_error_without_network(provider):
    client = create_llm_client(provider, settings())
    assert "API key missing" in client.check()
    with pytest.raises(LLMError, match="API key missing"):
        client.invoke(model="m", schema=IntentDecision, system="s", user="u")


@pytest.mark.parametrize("provider,key_field,model", [
    ("openai", "openai_api_key", "gpt-4.1-mini"),
    ("gemini", "gemini_api_key", "gemini-2.5-flash"),
    ("anthropic", "anthropic_api_key", "claude-sonnet-5-5"),
    ("groq", "groq_api_key", "llama-3.3-70b-versatile"),
    ("openrouter", "openrouter_api_key", "google/gemini-2.5-flash"),
])
def test_clients_build_chat_models_with_keys(provider, key_field, model):
    client = create_llm_client(provider, settings(**{key_field: "test-key"}))
    assert client.check() is None
    chat = client.build_chat_model(model)
    assert chat is not None


def test_openai_compatible_needs_base_url():
    assert "BASE_URL" in create_llm_client("openai_compatible", settings()).check()
    ok = create_llm_client("openai_compatible", settings(openai_compatible_base_url="http://localhost:1234/v1"))
    assert ok.check() is None


def test_per_agent_provider_routing():
    s = settings(llm_provider="ollama", sql_provider="openai", sql_model="gpt-4.1", openai_api_key="k",
                 insight_provider="gemini", insight_model="gemini-2.5-flash", gemini_api_key="g")
    router = AgentModelRouter(s)
    assert router.describe("router") == "ollama:qwen2.5:3b"
    assert router.describe("sql") == "openai:gpt-4.1"
    assert router.describe("insight") == "gemini:gemini-2.5-flash"
    assert router.client("chart").provider == "ollama"
    assert router.client("router") is router.client("chart")  # clients are shared per provider


def test_empty_env_values_mean_unset():
    s = settings(sql_provider="", openai_api_key="")
    assert s.agent_provider("sql") == "ollama" and s.openai_api_key is None


def test_unknown_provider():
    with pytest.raises(ValueError, match="Unknown LLM provider"):
        create_llm_client("nope", settings())


# ---------------------------------------------------------------- database clients


@pytest.mark.parametrize("url,cls,dialect", [
    ("postgresql+psycopg://u:p@h/db", PostgresDataSource, "postgres"),
    ("mysql+pymysql://u:p@h/db", MySQLDataSource, "mysql"),
    ("sqlite:///x.db", SQLiteDataSource, "sqlite"),
    ("mssql+pyodbc://u:p@dsn", SQLServerDataSource, "tsql"),
])
def test_datasource_factory_picks_client(url, cls, dialect):
    try:
        ds = create_datasource(url, schema="s", max_rows=10, timeout_ms=1000)
    except ModuleNotFoundError as e:  # DB driver not installed: the mapping is what we test
        pytest.skip(f"driver not installed: {e.name}")
    assert isinstance(ds, cls) and ds.dialect == dialect


def test_unknown_backend_falls_back_to_generic(monkeypatch):
    import app.datasources.factory as f

    monkeypatch.setitem(f.GENERIC_DIALECTS, "sqlite", "sqlite")
    monkeypatch.delitem(f.DATASOURCES, "sqlite")
    ds = create_datasource("sqlite://", schema=None, max_rows=10, timeout_ms=1000)
    assert isinstance(ds, GenericDataSource) and ds.dialect == "sqlite"


@pytest.fixture
def sqlite_db(tmp_path):
    path = tmp_path / "sc.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE shipments (shipment_id INTEGER PRIMARY KEY, carrier TEXT, promised_date TEXT, delivered_date TEXT);
        INSERT INTO shipments VALUES (1, 'RapidRoute', '2026-01-05', '2026-01-08'),
                                     (2, 'RapidRoute', '2026-01-05', '2026-01-05'),
                                     (3, 'SwiftFreight', '2026-01-05', '2026-01-04');
    """)
    con.commit()
    con.close()
    return create_datasource(f"sqlite:///{path}", schema="ignored", max_rows=2, timeout_ms=1000)


def test_sqlite_datasource_runs_reads_and_blocks_writes(sqlite_db):
    assert sqlite_db.schema is None and sqlite_db.ping()
    res = sqlite_db.run_readonly_query("SELECT carrier, promised_date FROM shipments ORDER BY shipment_id")
    assert res.row_count == 2 and res.truncated  # max_rows=2 of 3
    assert [c.kind for c in res.columns] == ["string", "date"]
    with pytest.raises(Exception, match="readonly|read-only|query_only"):
        sqlite_db.run_readonly_query("DELETE FROM shipments")


def test_validator_respects_dialect_and_schemaless():
    tsql = validate_sql("SELECT carrier FROM shipments", allowed_tables={"shipments"}, schema=None,
                        max_rows=100, dialect="tsql")
    assert tsql.ok and "TOP 101" in tsql.sql
    qualified = validate_sql("SELECT * FROM main.shipments", allowed_tables={"shipments"}, schema=None,
                             max_rows=100, dialect="sqlite")
    assert not qualified.ok


def test_graph_end_to_end_on_sqlite(sqlite_db):
    llm = FakeLLM({
        IntentDecision: [IntentDecision(intent="data_question", standalone_question="on-time % by carrier")],
        SQLGeneration: [SQLGeneration(reasoning="", sql=(
            "SELECT carrier, ROUND(100.0 * AVG(CASE WHEN delivered_date <= promised_date THEN 1 ELSE 0 END), 1) "
            "AS on_time_pct FROM shipments GROUP BY carrier ORDER BY on_time_pct"))],
        ChartSpec: [LLMError("skip")],  # agents fall back gracefully
        InsightDraft: [LLMError("skip")],
    })
    sqlite_db.max_rows = 100
    final, _ = run(llm, None, datasource=sqlite_db)
    assert final["status"] == "success"
    assert final["result"].rows == [{"carrier": "RapidRoute", "on_time_pct": 50.0},
                                    {"carrier": "SwiftFreight", "on_time_pct": 100.0}]
    sql_system = llm.systems[1]
    assert "SQLite" in sql_system and "julianday" in sql_system and "unqualified table names" in sql_system


def test_ollama_answers_have_a_length_limit():
    from app.llm.providers import OllamaClient

    model = OllamaClient(Settings(ollama_max_tokens=500, ollama_think="off")).build_chat_model("qwen2.5:3b")
    assert model.num_predict == 500  # without it, a model that repeats itself never stops
