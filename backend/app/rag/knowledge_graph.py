"""Turn the business metadata (tables.yaml + glossary.yaml) into a knowledge graph: nodes and edges.

Pure Python (no database), so it can be tested and reused by any graph store.

Nodes (every node also carries the label `Meta` and a unique `key`):
    (:Table  {key: "invoices"})
    (:Column {key: "invoices.status"})
    (:Term   {key: "term:Revenue"})                  business glossary term
    (:Value  {key: "invoices.status=Overdue"})       example value of a categorical column
    (:Example {key: "example:3"})                    a solved question + its correct SQL (few-shot memory);
                                                     NOT labelled Meta: searched separately from the schema

Edges:
    (Table)-[:HAS_COLUMN]->(Column)
    (Column)-[:REFERENCES]->(Column)                 foreign key
    (Table)-[:JOINS {on}]->(Table)                   derived from the foreign key (child -> parent)
    (Column)-[:HAS_VALUE]->(Value)
    (Term)-[:DEFINED_ON]->(Table)                    tables the glossary term is computed from
    (Term)-[:USES_COLUMN]->(Column)                  columns named in the term's SQL hint
    (Example)-[:USES_TABLE]->(Table)                 tables the example's SQL reads
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from app.services.metadata import Catalog

_IDENT = re.compile(r"\b([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\b")
_WORD = re.compile(r"[a-z_][a-z0-9_]*")


@dataclass
class KGNode:
    label: str  # Table | Column | Term | Value | Example
    key: str
    props: dict
    search_text: str  # what keyword (full-text) search matches against
    embed_text: str  # what gets embedded for semantic search (more context than search_text)


@dataclass
class KGEdge:
    type: str
    src: str  # node key
    dst: str  # node key
    props: dict = field(default_factory=dict)


@dataclass
class KnowledgeGraph:
    nodes: list[KGNode]
    edges: list[KGEdge]
    fingerprint: str  # changes whenever the metadata changes

    def node(self, key: str) -> KGNode:
        return self._by_key[key]

    def __post_init__(self) -> None:
        self._by_key = {n.key: n for n in self.nodes}


def _words(name: str) -> str:
    return name.replace("_", " ")


def term_key(term: str) -> str:
    return f"term:{term}"


def build_knowledge_graph(catalog: Catalog) -> KnowledgeGraph:
    nodes: list[KGNode] = []
    edges: list[KGEdge] = []
    columns_by_table = {t.name: {c.name for c in t.columns} for t in catalog.tables}
    fk = {r.from_: r.to for r in catalog.relationships}

    for t in catalog.tables:
        col_list = ", ".join(c.name for c in t.columns)
        nodes.append(KGNode(
            label="Table", key=t.name,
            props={"name": t.name, "description": t.description.strip(), "primary_key": t.primary_key},
            search_text=f"{_words(t.name)} {t.description}",
            embed_text=f"Table {t.name}: {t.description.strip()} Columns: {col_list}.",
        ))
        for c in t.columns:
            ckey = f"{t.name}.{c.name}"
            examples = [str(e) for e in c.examples]
            nodes.append(KGNode(
                label="Column", key=ckey,
                props={"name": c.name, "table": t.name, "type": c.type, "description": c.description,
                       "examples": examples, "is_pk": c.name == t.primary_key, "fk": fk.get(ckey)},
                search_text=f"{_words(c.name)} {c.description} {' '.join(examples)}",
                embed_text=(f"Column {c.name} of table {t.name} ({c.type}): {c.description}"
                            + (f" Examples: {', '.join(examples)}." if examples else "")),
            ))
            edges.append(KGEdge("HAS_COLUMN", t.name, ckey))
            if c.type == "text":
                for v in examples:
                    vkey = f"{ckey}={v}"
                    nodes.append(KGNode(
                        label="Value", key=vkey, props={"value": v, "column": ckey},
                        search_text=v, embed_text=f"{v} ({_words(c.name)} of {t.name})",
                    ))
                    edges.append(KGEdge("HAS_VALUE", ckey, vkey))

    for r in catalog.relationships:
        edges.append(KGEdge("REFERENCES", r.from_, r.to))
        child, parent = r.from_.split(".")[0], r.to.split(".")[0]
        edges.append(KGEdge("JOINS", child, parent, {"on": f"{r.from_} = {r.to}"}))

    for g in catalog.glossary:
        k = term_key(g.term)
        nodes.append(KGNode(
            label="Term", key=k,
            props={"name": g.term, "synonyms": g.synonyms, "definition": g.definition, "sql_hint": g.sql_hint,
                   "tables": g.tables},
            search_text=f"{g.term} {' '.join(g.synonyms)} {g.definition}",
            embed_text=f"{g.term} (also called {', '.join(g.synonyms) or g.term}): {g.definition}",
        ))
        for tname in g.tables:
            if tname in columns_by_table:
                edges.append(KGEdge("DEFINED_ON", k, tname))
        for col in sorted(_hint_columns(g.sql_hint, g.tables, columns_by_table)):
            edges.append(KGEdge("USES_COLUMN", k, col))

    known = set(columns_by_table)
    for i, ex in enumerate(catalog.examples):
        k = f"example:{i}"
        nodes.append(KGNode(label="Example", key=k, props={"question": ex.question, "sql": ex.sql.strip()},
                            search_text=ex.question, embed_text=ex.question))
        for tname in sorted(_sql_tables(ex.sql) & known):
            edges.append(KGEdge("USES_TABLE", k, tname))

    fingerprint = hashlib.sha256(
        repr(([(n.key, n.embed_text) for n in nodes], [(e.type, e.src, e.dst) for e in edges])).encode()
    ).hexdigest()[:16]
    return KnowledgeGraph(nodes=nodes, edges=edges, fingerprint=fingerprint)


def _sql_tables(sql: str) -> set[str]:
    import sqlglot
    from sqlglot import exp

    try:
        return {t.name for t in sqlglot.parse_one(sql, read="postgres").find_all(exp.Table)}
    except Exception:  # noqa: BLE001
        return set()


def _hint_columns(hint: str, term_tables: list[str], columns_by_table: dict[str, set[str]]) -> set[str]:
    """Columns referenced in a glossary SQL hint: `table.column`, or a bare column of one of the term's tables."""
    found: set[str] = set()
    text = hint.lower()
    for table, col in _IDENT.findall(text):
        if col in columns_by_table.get(table, set()):
            found.add(f"{table}.{col}")
    for word in _WORD.findall(text):
        for table in term_tables:
            if word in columns_by_table.get(table, set()):
                found.add(f"{table}.{word}")
    return found
