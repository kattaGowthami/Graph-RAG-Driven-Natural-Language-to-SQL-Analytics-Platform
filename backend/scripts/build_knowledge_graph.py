"""Build (or rebuild) the metadata knowledge graph used by Graph RAG.

Usage:  uv run python scripts/build_knowledge_graph.py
Run it once, and again whenever metadata/tables.yaml or metadata/glossary.yaml change.
Reads NEO4J_* and EMBEDDING_* from backend/.env. Safe to re-run: it replaces only the metadata graph
(nodes labelled Meta + the MetaInfo node), nothing else in the database.
"""

from __future__ import annotations

import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.llm.embeddings import create_embedder
from app.rag.factory import build_graph, create_graph_store
from app.rag.knowledge_graph import build_knowledge_graph
from app.services.metadata import load_catalog


def main() -> None:
    s = get_settings()
    if s.graph_store != "neo4j":
        sys.exit("GRAPH_STORE=memory builds the graph automatically at start-up; nothing to do.")
    catalog = load_catalog()
    kg = build_knowledge_graph(catalog)
    print(f"Metadata: {len(catalog.tables)} tables, {len(catalog.glossary)} glossary terms")
    print("Nodes:", dict(Counter(n.label for n in kg.nodes)))
    print("Edges:", dict(Counter(e.type for e in kg.edges)))

    embedder = create_embedder(s)
    print(f"Embeddings: {embedder.label if embedder else 'none (keyword search only)'}")
    store = create_graph_store(s)
    start = time.perf_counter()
    try:
        info = build_graph(store, catalog, embedder)
    finally:
        store.close()
    print(f"Built in {time.perf_counter() - start:.1f}s on {s.neo4j_uri}: {info}")
    print("Next: set SCHEMA_CONTEXT_MODE=graph_rag in backend/.env and restart the backend.")


if __name__ == "__main__":
    main()
