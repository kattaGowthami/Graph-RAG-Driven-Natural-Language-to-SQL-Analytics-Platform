"""Graph stores: where the metadata knowledge graph lives and how it is searched.

`GraphStore` is the interface the retriever uses. Two implementations:

- `Neo4jGraphStore`: Neo4j (Aura or self-hosted). Full-text index (English analyzer) for keyword search,
  vector index for semantic search, Cypher for graph expansion and shortest join paths.
- `InMemoryGraphStore`: the same operations in plain Python. Used by tests and when GRAPH_STORE=memory.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from app.rag.knowledge_graph import KnowledgeGraph

FULLTEXT_INDEX = "meta_fulltext"
VECTOR_INDEX = "meta_vector"
EXAMPLE_INDEX = "example_vector"
NODE_LABELS = ("Table", "Column", "Term", "Value")  # schema nodes, labelled Meta and searched for seeds

STOPWORDS = frozenset("""
a an and are as at be by can do does for from get give has have how i in is it its last me my next of on or our
per please show tell than that the their them then there these this those to us was we were what when where which
who whose why will with would you your each every all any much many top list compare vs versus
""".split())
_TOKEN = re.compile(r"[a-z0-9]+")
_LUCENE_SPECIAL = re.compile(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)')


@dataclass(frozen=True)
class Hit:
    key: str
    label: str
    score: float


@dataclass(frozen=True)
class SeedTarget:
    """Where a search hit points in the schema: a table, and optionally one of its columns."""

    key: str  # the hit's node key
    table: str
    column: str | None  # "table.column"
    via: str  # table | column | value | term (a column the term uses) | term_table (a table the term is defined on)


@dataclass(frozen=True)
class ExampleHit:
    question: str
    sql: str
    score: float


@dataclass(frozen=True)
class JoinPath:
    tables: tuple[str, ...]
    joins: tuple[str, ...]  # "a.x = b.y" for each hop


class GraphStore(Protocol):
    name: str

    def info(self) -> dict | None: ...

    def keyword_search(self, text: str, k: int) -> list[Hit]: ...

    def vector_search(self, vector: list[float], k: int) -> list[Hit]: ...

    def seed_targets(self, keys: list[str]) -> list[SeedTarget]: ...

    def join_paths(self, pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list[JoinPath]]: ...

    def column_similarities(self, tables: list[str], vector: list[float]) -> dict[str, float]: ...

    def similar_examples(self, vector: list[float], k: int) -> list[ExampleHit]: ...

    def rebuild(self, kg: KnowledgeGraph, embeddings: dict[str, list[float]] | None, embedding: str | None) -> dict:
        ...

    def close(self) -> None: ...


def query_terms(text: str) -> list[str]:
    seen: list[str] = []
    for tok in _TOKEN.findall(text.lower()):
        if len(tok) > 1 and tok not in STOPWORDS and not tok.isdigit() and tok not in seen:
            seen.append(tok)
    return seen


def _build_info(kg: KnowledgeGraph, embeddings: dict | None, embedding: str | None) -> dict:
    dims = len(next(iter(embeddings.values()))) if embeddings else 0
    return {"fingerprint": kg.fingerprint, "embedding": embedding if embeddings else None, "dims": dims,
            "built_at": datetime.now(UTC).isoformat(timespec="seconds"), "nodes": len(kg.nodes),
            "edges": len(kg.edges)}


# --------------------------------------------------------------------------- Neo4j


class Neo4jGraphStore:
    name = "neo4j"

    def __init__(self, uri: str, username: str, password: str, database: str | None = None) -> None:
        from neo4j import GraphDatabase

        # The db.index.*.queryNodes procedures are deprecated in favour of Cypher 25's SEARCH clause but still
        # supported on Neo4j 5 (Aura); silence the per-query deprecation notices.
        self._driver = GraphDatabase.driver(uri, auth=(username, password),
                                            notifications_disabled_classifications=["DEPRECATION"])
        self._db = database

    def _q(self, cypher: str, **params) -> list[dict]:
        records, _, _ = self._driver.execute_query(cypher, params, database_=self._db)
        return [r.data() for r in records]

    def close(self) -> None:
        self._driver.close()

    def info(self) -> dict | None:
        rows = self._q("MATCH (m:MetaInfo) RETURN properties(m) AS p LIMIT 1")
        return rows[0]["p"] if rows else None

    # ---- build

    def rebuild(self, kg: KnowledgeGraph, embeddings: dict[str, list[float]] | None, embedding: str | None) -> dict:
        self._q("MATCH (n:Meta) DETACH DELETE n")
        self._q("MATCH (n:Example) DETACH DELETE n")
        self._q("MATCH (m:MetaInfo) DELETE m")
        self._q("CREATE CONSTRAINT meta_key IF NOT EXISTS FOR (n:Meta) REQUIRE n.key IS UNIQUE")
        self._q("CREATE CONSTRAINT example_key IF NOT EXISTS FOR (n:Example) REQUIRE n.key IS UNIQUE")
        for label in NODE_LABELS:
            rows = [{"key": n.key, "props": {k: v for k, v in n.props.items() if v is not None},
                     "search_text": n.search_text, "embed_text": n.embed_text,
                     "embedding": (embeddings or {}).get(n.key)}
                    for n in kg.nodes if n.label == label]
            if rows:
                self._q(f"""UNWIND $rows AS r
                            CREATE (n:Meta:{label})
                            SET n = r.props, n.key = r.key, n.search_text = r.search_text,
                                n.embed_text = r.embed_text, n.embedding = r.embedding""", rows=rows)
        examples = [{"key": n.key, "props": n.props, "embedding": (embeddings or {}).get(n.key)}
                    for n in kg.nodes if n.label == "Example"]
        if examples:
            self._q("""UNWIND $rows AS r
                       CREATE (n:Example) SET n = r.props, n.key = r.key, n.embedding = r.embedding""", rows=examples)
        by_type: dict[str, list[dict]] = defaultdict(list)
        for e in kg.edges:
            by_type[e.type].append({"src": e.src, "dst": e.dst, "props": e.props})
        for etype, rows in by_type.items():
            self._q(f"""UNWIND $rows AS r
                        MATCH (a {{key: r.src}}), (b:Meta {{key: r.dst}})
                        WHERE a:Meta OR a:Example
                        CREATE (a)-[e:{etype}]->(b) SET e = r.props""", rows=rows)

        self._q(f"DROP INDEX {FULLTEXT_INDEX} IF EXISTS")
        self._q(f"""CREATE FULLTEXT INDEX {FULLTEXT_INDEX} FOR (n:{'|'.join(NODE_LABELS)}) ON EACH [n.search_text]
                    OPTIONS {{indexConfig: {{`fulltext.analyzer`: 'english'}}}}""")
        self._q(f"DROP INDEX {VECTOR_INDEX} IF EXISTS")
        self._q(f"DROP INDEX {EXAMPLE_INDEX} IF EXISTS")
        info = _build_info(kg, embeddings, embedding)
        if embeddings:
            for index, label in ((VECTOR_INDEX, "Meta"), (EXAMPLE_INDEX, "Example")):
                self._q(f"""CREATE VECTOR INDEX {index} FOR (n:{label}) ON n.embedding
                            OPTIONS {{indexConfig: {{`vector.dimensions`: {int(info['dims'])},
                                                     `vector.similarity_function`: 'cosine'}}}}""")
        self._q("CALL db.awaitIndexes(300)")
        self._q("CREATE (m:MetaInfo) SET m = $info", info=info)
        return info

    # ---- retrieval

    def keyword_search(self, text: str, k: int) -> list[Hit]:
        terms = query_terms(text)
        if not terms:
            return []
        lucene = " OR ".join(_LUCENE_SPECIAL.sub(r"\\\1", t) for t in terms)
        rows = self._q(f"""CALL db.index.fulltext.queryNodes('{FULLTEXT_INDEX}', $q, {{limit: $k}})
                           YIELD node, score
                           RETURN node.key AS key, [l IN labels(node) WHERE l <> 'Meta'][0] AS label, score""",
                       q=lucene, k=k)
        return [Hit(r["key"], r["label"], float(r["score"])) for r in rows]

    def vector_search(self, vector: list[float], k: int) -> list[Hit]:
        rows = self._q(f"""CALL db.index.vector.queryNodes('{VECTOR_INDEX}', $k, $v) YIELD node, score
                           RETURN node.key AS key, [l IN labels(node) WHERE l <> 'Meta'][0] AS label, score""",
                       k=k, v=vector)
        return [Hit(r["key"], r["label"], float(r["score"])) for r in rows]

    def seed_targets(self, keys: list[str]) -> list[SeedTarget]:
        rows = self._q("""
            UNWIND $keys AS k
            MATCH (n:Meta {key: k})
            CALL (n) {
                WITH n WHERE n:Table
                RETURN n.key AS table, null AS column, 'table' AS via
              UNION
                MATCH (t:Table)-[:HAS_COLUMN]->(n:Column)
                RETURN t.key AS table, n.key AS column, 'column' AS via
              UNION
                MATCH (t:Table)-[:HAS_COLUMN]->(c:Column)-[:HAS_VALUE]->(n:Value)
                RETURN t.key AS table, c.key AS column, 'value' AS via
              UNION
                MATCH (n:Term)-[:USES_COLUMN]->(c:Column)<-[:HAS_COLUMN]-(t:Table)
                RETURN t.key AS table, c.key AS column, 'term' AS via
              UNION
                MATCH (n:Term)-[:DEFINED_ON]->(t:Table)
                RETURN t.key AS table, null AS column, 'term_table' AS via
            }
            RETURN k AS key, table, column, via""", keys=keys)
        return [SeedTarget(r["key"], r["table"], r["column"], r["via"]) for r in rows]

    def join_paths(self, pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list[JoinPath]]:
        if not pairs:
            return {}
        rows = self._q("""
            UNWIND $pairs AS p
            MATCH (a:Meta:Table {key: p[0]}), (b:Meta:Table {key: p[1]})
            MATCH path = allShortestPaths((a)-[:JOINS*..6]-(b))
            RETURN p[0] AS a, p[1] AS b, [x IN nodes(path) | x.key] AS tables,
                   [r IN relationships(path) | r.on] AS joins""", pairs=[list(p) for p in pairs])
        out: dict[tuple[str, str], list[JoinPath]] = defaultdict(list)
        for r in rows:
            out[(r["a"], r["b"])].append(JoinPath(tuple(r["tables"]), tuple(r["joins"])))
        return dict(out)

    def similar_examples(self, vector: list[float], k: int) -> list[ExampleHit]:
        try:
            rows = self._q(f"""CALL db.index.vector.queryNodes('{EXAMPLE_INDEX}', $k, $v) YIELD node, score
                               RETURN node.question AS question, node.sql AS sql, score""", k=k, v=vector)
        except Exception:  # noqa: BLE001 - graph built before examples existed: no index yet
            return []
        return [ExampleHit(r["question"], r["sql"], float(r["score"])) for r in rows]

    def column_similarities(self, tables: list[str], vector: list[float]) -> dict[str, float]:
        rows = self._q("""
            MATCH (t:Meta:Table)-[:HAS_COLUMN]->(c:Column)
            WHERE t.key IN $tables AND c.embedding IS NOT NULL
            RETURN c.key AS key, vector.similarity.cosine(c.embedding, $v) AS sim""", tables=tables, v=vector)
        return {r["key"]: float(r["sim"]) for r in rows}


# --------------------------------------------------------------------------- in-memory


def _stem(tok: str) -> str:
    for suffix in ("ies", "es", "s"):
        if len(tok) > 4 and tok.endswith(suffix):
            return tok[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return tok


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class InMemoryGraphStore:
    """The same graph and operations as Neo4j, in Python. No server; rebuilt at start-up."""

    name = "memory"

    def __init__(self) -> None:
        self._kg: KnowledgeGraph | None = None
        self._emb: dict[str, list[float]] = {}
        self._info: dict | None = None

    def close(self) -> None:  # nothing to release
        pass

    def info(self) -> dict | None:
        return self._info

    def rebuild(self, kg: KnowledgeGraph, embeddings: dict[str, list[float]] | None, embedding: str | None) -> dict:
        self._kg, self._emb = kg, dict(embeddings or {})
        self._out: dict[str, list] = defaultdict(list)
        self._in: dict[str, list] = defaultdict(list)
        self._joins: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for e in kg.edges:
            self._out[e.src].append(e)
            self._in[e.dst].append(e)
            if e.type == "JOINS":
                self._joins[e.src].append((e.dst, e.props["on"]))
                self._joins[e.dst].append((e.src, e.props["on"]))
        self._examples = [n for n in kg.nodes if n.label == "Example"]
        schema_nodes = [n for n in kg.nodes if n.label != "Example"]
        self._tokens = {n.key: {_stem(t) for t in _TOKEN.findall(n.search_text.lower())} for n in schema_nodes}
        df: dict[str, int] = defaultdict(int)
        for toks in self._tokens.values():
            for t in toks:
                df[t] += 1
        self._idf = {t: math.log(1 + len(schema_nodes) / c) for t, c in df.items()}
        self._info = _build_info(kg, embeddings, embedding)
        return self._info

    def keyword_search(self, text: str, k: int) -> list[Hit]:
        terms = {_stem(t) for t in query_terms(text)}
        scored = []
        for n in self._kg.nodes:
            if n.key not in self._tokens:
                continue
            score = sum(self._idf.get(t, 0.0) for t in terms & self._tokens[n.key])
            if score > 0:
                scored.append(Hit(n.key, n.label, score / math.sqrt(len(self._tokens[n.key]) or 1)))
        return sorted(scored, key=lambda h: -h.score)[:k]

    def vector_search(self, vector: list[float], k: int) -> list[Hit]:
        scored = [Hit(key, self._kg.node(key).label, (1 + _cosine(vector, v)) / 2) for key, v in self._emb.items()
                  if key in self._tokens]
        return sorted(scored, key=lambda h: -h.score)[:k]

    def seed_targets(self, keys: list[str]) -> list[SeedTarget]:
        out: list[SeedTarget] = []
        for key in keys:
            node = self._kg.node(key)
            if node.label == "Table":
                out.append(SeedTarget(key, key, None, "table"))
            elif node.label == "Column":
                out.append(SeedTarget(key, node.props["table"], key, "column"))
            elif node.label == "Value":
                col = node.props["column"]
                out.append(SeedTarget(key, col.split(".")[0], col, "value"))
            elif node.label == "Term":
                for e in self._out[key]:
                    if e.type == "USES_COLUMN":
                        out.append(SeedTarget(key, e.dst.split(".")[0], e.dst, "term"))
                    elif e.type == "DEFINED_ON":
                        out.append(SeedTarget(key, e.dst, None, "term_table"))
        return out

    def join_paths(self, pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list[JoinPath]]:
        return {(a, b): self._all_shortest(a, b) for a, b in pairs}

    def _all_shortest(self, a: str, b: str) -> list[JoinPath]:
        if a == b:
            return [JoinPath((a,), ())]
        paths: list[JoinPath] = []
        queue = deque([((a,), ())])
        best: int | None = None
        while queue:
            tables, joins = queue.popleft()
            if best is not None and len(tables) > best:
                break
            for nxt, on in self._joins.get(tables[-1], []):
                if nxt in tables:
                    continue
                path = (tables + (nxt,), joins + (on,))
                if nxt == b:
                    best = len(path[0])
                    paths.append(JoinPath(*path))
                elif best is None and len(path[0]) <= 6:
                    queue.append(path)
        return paths

    def similar_examples(self, vector: list[float], k: int) -> list[ExampleHit]:
        scored = [ExampleHit(n.props["question"], n.props["sql"], (1 + _cosine(vector, self._emb[n.key])) / 2)
                  for n in self._examples if n.key in self._emb]
        return sorted(scored, key=lambda e: -e.score)[:k]

    def column_similarities(self, tables: list[str], vector: list[float]) -> dict[str, float]:
        return {key: _cosine(vector, v) for key, v in self._emb.items()
                if self._kg.node(key).label == "Column" and key.split(".")[0] in tables}
