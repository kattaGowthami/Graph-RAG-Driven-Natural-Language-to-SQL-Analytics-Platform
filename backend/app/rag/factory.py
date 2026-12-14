"""Build the graph store, the embedder and the Graph RAG provider from settings."""

from __future__ import annotations

from app.config import Settings, get_settings
from app.llm.embeddings import Embedder, create_embedder
from app.rag.graph_store import GraphStore, InMemoryGraphStore, Neo4jGraphStore
from app.rag.knowledge_graph import build_knowledge_graph
from app.rag.retriever import GraphRAGSchemaProvider
from app.services.metadata import Catalog, load_catalog


def create_graph_store(settings: Settings | None = None) -> GraphStore:
    s = settings or get_settings()
    if s.graph_store == "memory":
        return InMemoryGraphStore()
    if not s.neo4j_uri or not s.neo4j_password:
        raise ValueError("GRAPH_STORE=neo4j needs NEO4J_URI and NEO4J_PASSWORD in backend/.env.")
    return Neo4jGraphStore(s.neo4j_uri, s.neo4j_username, s.neo4j_password.get_secret_value(), s.neo4j_database)


def build_graph(store: GraphStore, catalog: Catalog, embedder: Embedder | None) -> dict:
    """(Re)create the knowledge graph in the store, with embeddings when an embedder is configured."""
    kg = build_knowledge_graph(catalog)
    embeddings = None
    if embedder is not None:
        vectors = embedder.embed_documents([n.embed_text for n in kg.nodes])
        embeddings = {n.key: v for n, v in zip(kg.nodes, vectors, strict=True)}
    return store.rebuild(kg, embeddings, getattr(embedder, "label", None))


def create_graph_rag_provider(settings: Settings | None = None) -> GraphRAGSchemaProvider:
    s = settings or get_settings()
    catalog = load_catalog()
    store = create_graph_store(s)
    embedder = create_embedder(s)
    if isinstance(store, InMemoryGraphStore):  # nothing persisted: build it now
        build_graph(store, catalog, embedder)
    return GraphRAGSchemaProvider(store, catalog, s, embedder)
