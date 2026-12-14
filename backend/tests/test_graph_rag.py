"""Graph RAG tests on the in-memory graph store (no Neo4j, no embeddings, no LLM)."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.rag.factory import build_graph
from app.rag.graph_store import Hit, InMemoryGraphStore
from app.rag.knowledge_graph import build_knowledge_graph
from app.rag.retriever import (
    GraphNotReadyError,
    GraphRAGSchemaProvider,
    connect_tables,
    fuse_hits,
    mentioned_tables,
    mentioned_terms,
    select_tables,
)
from app.schemas.agents import ChartSpec, InsightDraft, SQLGeneration
from app.services import metadata
from app.services.metadata import FallbackFullProvider, load_catalog
from tests.test_graph import RESULT, FakeLLM, intent, run

CATALOG = load_catalog()
SETTINGS = Settings(_env_file=None, graph_store="memory", embedding_provider="none")


@pytest.fixture(scope="module")
def store():
    s = InMemoryGraphStore()
    build_graph(s, CATALOG, embedder=None)
    return s


@pytest.fixture(scope="module")
def provider(store):
    return GraphRAGSchemaProvider(store, CATALOG, SETTINGS, embedder=None)


# --------------------------------------------------------------------------- knowledge graph


def test_knowledge_graph_has_schema_nodes_and_edges():
    kg = build_knowledge_graph(CATALOG)
    labels = {n.label for n in kg.nodes}
    assert labels == {"Table", "Column", "Term", "Value", "Example"}
    assert ("example:0", "invoices") in {(e.src, e.dst) for e in kg.edges if e.type == "USES_TABLE"}
    joins = [e for e in kg.edges if e.type == "JOINS"]
    assert len(joins) == len(CATALOG.relationships)
    uses = {(e.src, e.dst) for e in kg.edges if e.type == "USES_COLUMN"}
    assert ("term:Revenue", "invoices.subtotal") in uses
    assert ("term:Gross Margin", "products.unit_cost") in uses
    assert ("invoices.status", "invoices.status=Overdue") in {(e.src, e.dst) for e in kg.edges if e.type == "HAS_VALUE"}


def test_fingerprint_is_stable_and_changes_with_metadata():
    a, b = build_knowledge_graph(CATALOG), build_knowledge_graph(CATALOG)
    assert a.fingerprint == b.fingerprint
    changed = CATALOG.model_copy(deep=True)
    changed.tables[0].description += " (edited)"
    assert build_knowledge_graph(changed).fingerprint != a.fingerprint


# --------------------------------------------------------------------------- helpers


def test_fuse_hits_rewards_agreement():
    kw = [Hit("a", "Column", 10.0), Hit("b", "Column", 5.0), Hit("c", "Column", 1.0)]
    vec = [Hit("b", "Column", 0.9), Hit("c", "Column", 0.8)]
    fused = {h.key: h.score for h in fuse_hits(kw, vec)}
    assert fused["b"] > fused["a"]  # found by both searches


def test_select_tables_keeps_forced_and_applies_threshold():
    scores = {"a": 1.0, "b": 0.5, "c": 0.1}
    assert select_tables(scores, 0.35, 4) == ["a", "b"]
    assert select_tables(scores, 0.35, 4, forced=["c"]) == ["c", "a", "b"]
    assert select_tables(scores, 0.35, 1) == ["a"]


def test_mentions():
    tables = [t.name for t in CATALOG.tables]
    assert mentioned_tables("late shipments per warehouse", tables) == {"shipments", "warehouses"}
    assert "invoice_lines" in mentioned_tables("count invoice lines", tables)
    assert "term:Revenue" in mentioned_terms("Revenue by region", CATALOG)
    assert "term:On-Time Delivery Rate" in mentioned_terms("what is our OTD?", CATALOG)


def test_join_path_adds_bridge_tables(store):
    tables, joins = connect_tables(["products", "customers"], {"products": 1, "customers": 1}, store)
    assert set(tables) == {"products", "customers", "invoices", "invoice_lines"}
    assert "invoices.customer_id = customers.customer_id" in joins


# --------------------------------------------------------------------------- retrieval


@pytest.mark.parametrize(("question", "must_have"), [
    ("Which carriers have the worst on-time delivery rate?", {"shipments"}),
    ("How many out-of-stock items does each warehouse have?", {"inventory", "warehouses"}),
    ("Gross margin by product category", {"invoice_lines", "products"}),
    ("Top 5 products by revenue in the Electronics category", {"products", "invoice_lines"}),
    ("How much money is overdue, by customer segment?", {"invoices", "customers"}),
    ("Average lead time by supplier country", {"suppliers"}),
])
def test_retrieves_needed_tables(provider, question, must_have):
    ctx = provider.get_context(question)
    assert must_have <= set(ctx.tables), ctx.details
    assert len(ctx.text) < len(metadata.FullSchemaProvider(CATALOG).get_context("").text)
    assert ctx.allowed_tables == sorted(CATALOG.table_names)  # validation still accepts any real table


def test_context_lists_other_columns_and_joins(provider):
    ctx = provider.get_context("How many out-of-stock items does each warehouse have?")
    assert "other columns:" in ctx.text
    assert "inventory.warehouse_id = warehouses.warehouse_id" in ctx.text
    assert "Stockout" in ctx.text  # relevant glossary term
    assert ctx.details["reduction_pct"] > 50


def test_follow_up_favours_previous_tables(provider):
    q = "now split it by region"  # region exists in both customers and warehouses
    plain = provider.get_context(q).details["table_scores"]
    follow = provider.get_context(q, previous_sql="SELECT c.segment FROM invoices i JOIN customers c "
                                                   "ON i.customer_id = c.customer_id").details["table_scores"]
    assert follow["customers"] > plain["customers"]


def test_empty_graph_is_reported():
    with pytest.raises(GraphNotReadyError):
        GraphRAGSchemaProvider(InMemoryGraphStore(), CATALOG, SETTINGS)


def test_falls_back_to_full_schema_when_graph_unavailable(monkeypatch):
    bad = Settings(_env_file=None, schema_context_mode="graph_rag", graph_store="neo4j", neo4j_uri=None)
    monkeypatch.setattr(metadata, "get_settings", lambda: bad)
    metadata.get_schema_provider.cache_clear()
    try:
        p = metadata.get_schema_provider()
        assert isinstance(p, FallbackFullProvider)
        assert "NEO4J_URI" in p.get_context("x").details["fallback_reason"]
    finally:
        metadata.get_schema_provider.cache_clear()


# --------------------------------------------------------------------------- inside the agent graph


def test_pipeline_uses_retrieved_context(provider):
    llm = FakeLLM({
        type(intent()): [intent()],
        SQLGeneration: [SQLGeneration(reasoning="otd", sql="SELECT carrier, 1 AS on_time_pct FROM shipments "
                                                            "GROUP BY carrier")],
        ChartSpec: [ChartSpec(chart_type="bar", title="OTD", x_field="carrier", y_fields=["on_time_pct"])],
        InsightDraft: [InsightDraft(summary="RapidRoute is the least reliable carrier.")],
    })
    final, tracker = run(llm, lambda sql: RESULT, schema_provider=provider)
    assert final["status"] == "success"
    assert final["schema_mode"] == "graph_rag"
    sql_prompt = llm.systems[1]
    assert "TABLE shipments" in sql_prompt and "TABLE suppliers" not in sql_prompt
    step = next(s for s in tracker.steps if s.node == "load_schema_context")
    assert step.output["tables"] == ["shipments"]


def test_similar_examples_are_added_with_embeddings():
    """With an embedder, the closest solved question (from metadata/examples.yaml) is shown to the SQL agent."""

    class BagOfWordsEmbedder:  # deterministic stand-in for a real embedding model
        label = "test:bow"
        vocab = sorted({w for e in CATALOG.examples for w in e.question.lower().split()})

        def _vec(self, text):
            words = text.lower().split()
            return [1.0 if v in words else 0.0 for v in self.vocab] + [0.01]

        def embed_documents(self, texts):
            return [self._vec(t) for t in texts]

        def embed_query(self, text):
            return self._vec(text)

    emb = BagOfWordsEmbedder()
    s = InMemoryGraphStore()
    build_graph(s, CATALOG, emb)
    settings = SETTINGS.model_copy(update={"graph_rag_examples_k": 1, "graph_rag_example_min_score": 0.6})
    ctx = GraphRAGSchemaProvider(s, CATALOG, settings, embedder=emb).get_context(
        "Which carriers have the worst on-time delivery rate?")
    assert "Similar questions answered correctly before" in ctx.text
    assert ctx.details["examples"][0]["question"] == "Which carriers have the worst on-time delivery rate?"
