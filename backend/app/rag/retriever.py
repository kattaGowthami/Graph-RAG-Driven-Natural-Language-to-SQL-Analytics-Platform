"""Graph RAG schema retrieval: pick the tables and columns a question needs, instead of the whole schema.

Steps for each question (all recorded in the run trace):

1. Search: keyword search (full-text) + semantic search (vector) over the graph's nodes -> scored "seed" nodes.
2. Expand: each seed points to a table, and often a column, through the graph
   (Column -> its Table, Value -> Column -> Table, Term -> the Columns/Tables it is computed from).
3. Table selection: tables named in the question ("per warehouse") and tables whose columns a strongly matched
   business term uses ("revenue" -> invoices, invoice_lines) are always kept; the rest are ranked by the evidence
   pointing at them and the strongest ones are kept.
4. Join completion: shortest join paths in the graph connect the chosen tables, adding any bridge table
   needed for a valid join (e.g. invoice_lines between products and customers -> invoices).
5. Column selection: keys, join columns, name columns, date columns (for time questions), columns the seeds
   pointed at and the most similar columns are described in full; the remaining columns of the selected tables are
   listed by name only, as a safety net.
6. Render a compact schema context for the SQL agent, with only the relevant glossary terms and join keys.
"""

from __future__ import annotations

import re
import time
from collections import defaultdict
from itertools import combinations

import sqlglot
from sqlglot import exp

from app.config import Settings
from app.llm.embeddings import Embedder, EmbeddingError
from app.rag.graph_store import GraphStore, Hit, JoinPath, query_terms
from app.rag.knowledge_graph import build_knowledge_graph, term_key
from app.services.metadata import Catalog, SchemaContext, render_glossary, render_tables

VIA_WEIGHT = {"table": 1.0, "value": 0.9, "column": 0.8, "term": 0.75, "term_table": 0.4}
MIN_SEED_SCORE = 0.15
STRONG_TERM_SCORE = 0.5  # a glossary term matched at least this well must be represented by one of its tables
MAX_TERMS = 4
FOLLOW_UP_BONUS = 0.3  # share of the best table score added to tables the previous answer used


class GraphNotReadyError(RuntimeError):
    """The knowledge graph has not been built yet (run scripts/build_knowledge_graph.py)."""


class GraphRAGSchemaProvider:
    mode = "graph_rag"

    def __init__(self, store: GraphStore, catalog: Catalog, settings: Settings, embedder: Embedder | None = None):
        self.store, self.catalog, self.settings, self.embedder = store, catalog, settings, embedder
        self.warnings: list[str] = []
        info = store.info()
        if not info:
            raise GraphNotReadyError(
                f"The {store.name} knowledge graph is empty. Run: uv run python scripts/build_knowledge_graph.py")
        if info.get("fingerprint") != build_knowledge_graph(catalog).fingerprint:
            self.warnings.append("Metadata changed since the graph was built; rebuild it with "
                                 "scripts/build_knowledge_graph.py.")
        label = getattr(embedder, "label", None)
        self.use_vectors = bool(embedder and info.get("embedding") and info.get("embedding") == label)
        if embedder and not self.use_vectors:
            self.warnings.append(f"Graph embeddings ({info.get('embedding')}) differ from EMBEDDING_* ({label}); "
                                 "using keyword search only. Rebuild the graph to enable semantic search.")
        self._tables = {t.name: t for t in catalog.tables}
        self._full_tokens: int | None = None

    # ------------------------------------------------------------------ public

    def get_context(self, question: str, previous_sql: str | None = None) -> SchemaContext:
        start = time.perf_counter()
        s = self.settings
        warnings = list(self.warnings)

        vector = None
        if self.use_vectors:
            try:
                vector = self.embedder.embed_query(question)
            except EmbeddingError as e:
                warnings.append(f"Embedding failed, keyword search only: {e}")

        # 1. search
        keyword_hits = self.store.keyword_search(question, s.graph_rag_seed_k)
        vector_hits = self.store.vector_search(vector, s.graph_rag_seed_k) if vector else []
        seeds = fuse_hits(keyword_hits, vector_hits)
        seeds = [h for h in seeds if h.score >= MIN_SEED_SCORE][: s.graph_rag_seed_k]
        # glossary terms the question names outright ("revenue", "OTD") count as perfect matches
        named_terms = mentioned_terms(question, self.catalog)
        seed_score = {h.key: h.score for h in seeds}
        for k in named_terms:
            seed_score[k] = 1.0
        labels = {h.key: h.label for h in seeds}
        seeds = sorted((Hit(k, labels.get(k, "Term"), sc) for k, sc in seed_score.items()),
                       key=lambda h: (-h.score, h.key))

        # 2. expand seeds to tables/columns through the graph
        targets = self.store.seed_targets([h.key for h in seeds]) if seeds else []
        contributions: dict[str, list[float]] = defaultdict(list)
        seed_columns: set[str] = set()
        term_column_tables: dict[str, set[str]] = defaultdict(set)  # term -> tables of the columns it uses
        for t in targets:
            contributions[t.table].append(seed_score[t.key] * VIA_WEIGHT[t.via])
            if t.column:
                seed_columns.add(t.column)
            if t.via == "term" and t.column:
                term_column_tables[t.key].add(t.table)
        table_scores = {tbl: score_table(c) for tbl, c in contributions.items() if tbl in self._tables}
        named = mentioned_tables(question, list(self._tables))
        for tbl in named:
            table_scores.setdefault(tbl, 0.0)

        # follow-up questions: favour tables the previous answer used (only if the question points there too)
        previous_tables = tables_in_sql(previous_sql, set(self._tables)) if previous_sql else set()
        if previous_tables and table_scores:
            best = max(table_scores.values())
            for tbl in previous_tables & table_scores.keys():
                table_scores[tbl] += FOLLOW_UP_BONUS * best

        # 3. table selection: named tables + best scores, then make sure every strongly matched business term is
        #    represented by at least one of its tables (if none is there yet, add the tables its definition uses)
        chosen = select_tables(table_scores, s.graph_rag_table_threshold, s.graph_rag_max_tables,
                               [t for t in self._tables if t in named])
        term_tables: set[str] = set()
        for key, tbls in term_column_tables.items():
            if seed_score.get(key, 0.0) >= STRONG_TERM_SCORE and not tbls & set(chosen):
                term_tables |= tbls
        chosen += [t for t in self._tables if t in term_tables and t not in chosen]
        if not chosen:  # nothing matched at all: let the SQL agent see everything
            chosen = list(self._tables)
            warnings.append("No graph matches for this question; using all tables.")

        # 4. join completion
        tables, joins = connect_tables(chosen, table_scores, self.store, vector)

        # 5. column selection
        sims = self.store.column_similarities(tables, vector) if vector and s.graph_rag_columns_per_table else {}
        columns = self.select_columns(tables, joins, seed_columns, sims, s.graph_rag_columns_per_table,
                                      time_question=bool(TIME_WORDS.search(question)))

        # 6. glossary + render
        terms = [h.key.removeprefix("term:") for h in seeds if h.label == "Term"][:MAX_TERMS]
        terms += [k.removeprefix("term:") for k in named_terms if k.removeprefix("term:") not in terms]
        examples = []
        if vector and s.graph_rag_examples_k:
            examples = [e for e in self.store.similar_examples(vector, s.graph_rag_examples_k)
                        if e.score >= s.graph_rag_example_min_score]
        text = self.render(tables, columns, joins, terms, examples)

        approx = len(text) // 4
        full = self._full_approx_tokens()
        details = {
            "search": "keyword+vector" if vector else "keyword",
            "store": self.store.name,
            "tables": tables,
            "seed_tables": chosen,
            "bridge_tables": [t for t in tables if t not in chosen],
            "named_tables": sorted(named),
            "term_tables": sorted(term_tables),
            "named_terms": [k.removeprefix("term:") for k in named_terms],
            "table_scores": {k: round(v, 3) for k, v in sorted(table_scores.items(), key=lambda kv: -kv[1])},
            "columns": {t: sorted(c) for t, c in columns.items()},
            "joins": joins,
            "terms": terms,
            "examples": [{"question": e.question, "score": round(e.score, 3)} for e in examples],
            "top_seeds": [{"key": h.key, "type": h.label, "score": round(h.score, 3)} for h in seeds[:10]],
            "previous_tables": sorted(previous_tables),
            "approx_tokens": approx,
            "full_schema_approx_tokens": full,
            "reduction_pct": round(100 * (1 - approx / full), 1) if full else None,
            "retrieval_ms": int((time.perf_counter() - start) * 1000),
            "warnings": warnings,
        }
        return SchemaContext(mode=self.mode, text=text, tables=tables, allowed_tables=sorted(self._tables),
                             details=details)

    # ------------------------------------------------------------------ steps

    def select_columns(self, tables: list[str], joins: list[str], seed_columns: set[str], sims: dict[str, float],
                       per_table: int, time_question: bool = False) -> dict[str, set[str]]:
        join_cols = {side.strip() for j in joins for side in j.split("=")}
        out: dict[str, set[str]] = {}
        for tname in tables:
            t = self._tables[tname]
            keep = {c.name for c in t.columns
                    if c.name == t.primary_key
                    or f"{tname}.{c.name}" in join_cols | seed_columns
                    or c.name.endswith("_name")  # readable labels for grouping/ranking
                    or (time_question and c.type in ("date", "timestamp", "timestamptz"))}
            ranked = sorted((c.name for c in t.columns if c.name not in keep),
                            key=lambda c, tn=tname: -sims.get(f"{tn}.{c}", 0.0))
            keep.update(c for c in ranked[:per_table] if sims.get(f"{tname}.{c}", 0.0) > 0)
            out[tname] = keep
        return out

    def render(self, tables: list[str], columns: dict[str, set[str]], joins: list[str], terms: list[str],
               examples: list | None = None) -> str:
        c = self.catalog
        metas = [self._tables[t] for t in tables]
        parts = [f"### Tables (PostgreSQL schema `{c.schema_name}`): {len(tables)} of {len(c.tables)} tables, "
                 f"retrieved for this question\n{render_tables(c, metas, selected_columns=columns)}"]
        if joins:
            parts.append("### Join keys\n" + "\n".join(f"- {j}" for j in joins))
        glossary = [g for g in c.glossary if g.term in terms]
        if glossary:
            parts.append(f"### Business glossary (relevant terms)\n{render_glossary(glossary)}")
        if examples:
            shown = "\n\n".join(f"Q: {e.question}\nSQL: {' '.join(e.sql.split())}" for e in examples)
            parts.append("### Similar questions answered correctly before (follow their patterns; adapt, don't "
                         f"copy blindly)\n{shown}")
        return "\n\n".join(parts)

    def _full_approx_tokens(self) -> int:
        if self._full_tokens is None:
            from app.services.metadata import FullSchemaProvider

            self._full_tokens = len(FullSchemaProvider(self.catalog).get_context("").text) // 4
        return self._full_tokens


# --------------------------------------------------------------------------- pure helpers (unit-tested)


def fuse_hits(keyword: list[Hit], vector: list[Hit]) -> list[Hit]:
    """Normalise each search's scores to 0..1 and average them (a node found by both ranks highest)."""

    def normalise(hits: list[Hit]) -> dict[str, tuple[float, str]]:
        if not hits:
            return {}
        hi, lo = max(h.score for h in hits), min(h.score for h in hits)
        span = hi - lo
        return {h.key: ((h.score - lo) / span if span else 1.0, h.label) for h in hits}

    kw, vec = normalise(keyword), normalise(vector)
    weights = (0.5, 0.5) if kw and vec else (1.0, 1.0)
    fused = []
    for key in kw.keys() | vec.keys():
        label = (kw.get(key) or vec.get(key))[1]
        score = weights[0] * kw.get(key, (0.0,))[0] + weights[1] * vec.get(key, (0.0,))[0]
        fused.append(Hit(key, label, score))
    return sorted(fused, key=lambda h: (-h.score, h.key))


def score_table(contributions: list[float]) -> float:
    """Strongest piece of evidence, plus a little for each extra one (so wide tables don't win on volume)."""
    ordered = sorted(contributions, reverse=True)
    return ordered[0] + 0.25 * sum(ordered[1:4])


def select_tables(scores: dict[str, float], threshold: float, max_tables: int,
                  forced: list[str] | None = None) -> list[str]:
    """Forced tables first (always kept), then the best-scoring tables above the threshold, up to max_tables."""
    if not scores:
        return list(forced or [])
    best = max(scores.values()) or 1.0
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    chosen = sorted(forced or [], key=lambda t: (-scores.get(t, 0.0), t))
    for t, sc in ranked:
        if len(chosen) >= max_tables:
            break
        if t not in chosen and sc >= threshold * best:
            chosen.append(t)
    return chosen


TIME_WORDS = re.compile(
    r"\b((19|20)\d{2}|month\w*|year\w*|annual\w*|quarter\w*|week\w*|daily|days?|dates?|trends?|last|since|"
    r"ytd|mom|yoy|periods?|over time|recent\w*|today|yesterday)\b", re.IGNORECASE)


def _singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _phrase_words(text: str) -> str:
    return " " + " ".join(_singular(w) for w in query_terms(text.replace("-", " ").replace("_", " "))) + " "


def mentioned_terms(question: str, catalog: Catalog) -> list[str]:
    """Glossary terms whose name or a synonym appears in the question (word-boundary, plural-insensitive)."""
    words = _phrase_words(question)
    found = []
    for g in catalog.glossary:
        phrases = [_phrase_words(p) for p in [g.term, *g.synonyms]]
        if any(p.strip() and p in words for p in phrases):
            found.append(term_key(g.term))
    return found


def mentioned_tables(question: str, tables: list[str]) -> set[str]:
    """Tables the question names directly: "per warehouse" -> warehouses, "invoice lines" -> invoice_lines."""
    words = " " + " ".join(_singular(w) for w in query_terms(question.replace("-", " "))) + " "
    return {t for t in tables if f" {' '.join(_singular(p) for p in t.split('_'))} " in words}


def connect_tables(chosen: list[str], scores: dict[str, float], store: GraphStore,
                   vector: list[float] | None = None) -> tuple[list[str], list[str]]:
    """Greedy Steiner tree: attach each chosen table to the tree by its shortest join path.

    Among equally short paths, prefer the one whose bridge tables the question also points at, then the one whose
    bridge tables are closest in meaning to the question (e.g. shipments -> products through the invoice lines
    rather than through a shared warehouse).
    """
    if len(chosen) <= 1:
        return list(chosen), []
    paths = store.join_paths([(a, b) for a, b in combinations(chosen, 2)])

    def candidates(a: str, b: str) -> list[JoinPath]:
        if (a, b) in paths:
            return paths[(a, b)]
        return [JoinPath(tuple(reversed(p.tables)), tuple(reversed(p.joins))) for p in paths.get((b, a), [])]

    tree, joins = [chosen[0]], []
    for table in chosen[1:]:
        if table in tree:
            continue
        options = [p for member in tree for p in candidates(member, table)]
        if not options:  # not joinable: still include it, the SQL agent will see it standalone
            tree.append(table)
            continue
        shortest = min(len(p.tables) for p in options)
        options = [p for p in options if len(p.tables) == shortest]
        bridges = {t for p in options for t in p.tables[1:-1]}
        relevance = _table_relevance(store, sorted(bridges), vector) if len(options) > 1 and bridges else {}
        best = min(options, key=lambda p: (-sum(scores.get(t, 0.0) for t in p.tables[1:-1]),
                                           -sum(relevance.get(t, 0.0) for t in p.tables[1:-1])))
        for t in best.tables:
            if t not in tree:
                tree.append(t)
        for j in best.joins:
            if j not in joins:
                joins.append(j)
    return tree, joins


def _table_relevance(store: GraphStore, tables: list[str], vector: list[float] | None) -> dict[str, float]:
    """How close each table is to the question: its best column's similarity (empty without embeddings)."""
    if not vector:
        return {}
    best: dict[str, float] = {}
    for key, sim in store.column_similarities(tables, vector).items():
        table = key.split(".", 1)[0]
        best[table] = max(best.get(table, -1.0), sim)
    return best


def tables_in_sql(sql: str, known: set[str]) -> set[str]:
    try:
        stmt = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001 - any parse problem just means "no hint"
        return set()
    return {t.name.lower() for t in stmt.find_all(exp.Table) if t.name.lower() in known}
