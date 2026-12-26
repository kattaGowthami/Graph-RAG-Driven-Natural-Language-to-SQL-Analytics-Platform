"""Business metadata (tables.yaml, glossary.yaml) and schema-context providers.

- `FullSchemaProvider` (SCHEMA_CONTEXT_MODE=full): the whole schema + glossary goes into the SQL prompt (baseline).
- `GraphRAGSchemaProvider` (SCHEMA_CONTEXT_MODE=graph_rag, in app/rag): only the tables/columns retrieved from the
  metadata knowledge graph for each question. Both implement the `SchemaContextProvider` protocol.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.config import get_settings


class ColumnMeta(BaseModel):
    # Unknown keys usually mean an unquoted comma in tables.yaml split a description: fail loudly.
    model_config = ConfigDict(extra="forbid")

    name: str
    type: str
    description: str = ""
    examples: list[str] = Field(default_factory=list)


class TableMeta(BaseModel):
    name: str
    description: str
    primary_key: str | None = None
    columns: list[ColumnMeta]


class Relationship(BaseModel):
    from_: str = Field(alias="from")
    to: str


class GlossaryTerm(BaseModel):
    term: str
    synonyms: list[str] = Field(default_factory=list)
    definition: str
    sql_hint: str = ""
    tables: list[str] = Field(default_factory=list)


class SQLExample(BaseModel):
    """A question with a known-correct SQL query (metadata/examples.yaml)."""

    question: str
    sql: str


class DatasetInfo(BaseModel):
    """What the connected database is about (dataset.yaml). The defaults suit any database."""

    subject: str = "business"
    topics: str = "everything stored in them"
    areas: str = ""
    sql_rules: list[str] = Field(default_factory=list)
    starter_questions: list[str] = Field(default_factory=list)
    change_example: str | None = None


class Catalog(BaseModel):
    dataset: DatasetInfo = Field(default_factory=DatasetInfo)
    schema_name: str
    tables: list[TableMeta]
    relationships: list[Relationship]
    glossary: list[GlossaryTerm]
    examples: list[SQLExample] = Field(default_factory=list)

    @property
    def table_names(self) -> set[str]:
        return {t.name for t in self.tables}


class SchemaContext(BaseModel):
    mode: str
    text: str
    tables: list[str]  # tables described in the context
    allowed_tables: list[str] = Field(default_factory=list)  # tables the SQL validator accepts (default: `tables`)
    details: dict[str, Any] = Field(default_factory=dict)  # retrieval trace (scores, columns, joins, tokens, ...)


@lru_cache
def load_catalog(metadata_dir: Path | None = None) -> Catalog:
    d = metadata_dir or get_settings().metadata_dir
    tables_doc = yaml.safe_load((d / "tables.yaml").read_text(encoding="utf-8"))
    glossary_doc = yaml.safe_load((d / "glossary.yaml").read_text(encoding="utf-8"))
    return Catalog(
        dataset=DatasetInfo.model_validate(_optional_doc(d, "dataset.yaml")),
        schema_name=tables_doc["schema"],
        tables=[TableMeta.model_validate(t) for t in tables_doc["tables"]],
        relationships=[Relationship.model_validate(r) for r in tables_doc.get("relationships", [])],
        glossary=[GlossaryTerm.model_validate(g) for g in glossary_doc.get("terms", [])],
        examples=[SQLExample.model_validate(e) for e in _optional_doc(d, "examples.yaml").get("examples", [])],
    )


def _optional_doc(d: Path, name: str) -> dict:
    path = d / name
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {} if path.exists() else {}


def render_tables(catalog: Catalog, tables: list[TableMeta],
                  selected_columns: dict[str, set[str]] | None = None) -> str:
    """Describe tables for the SQL prompt. With `selected_columns`, only those columns are described in full and
    the rest of each table's columns are listed by name and type."""
    fks = {r.from_: r.to for r in catalog.relationships}
    out: list[str] = []
    for t in tables:
        out.append(f"TABLE {t.name} -- {t.description.strip()}")
        keep = selected_columns.get(t.name) if selected_columns is not None else None
        others = [c for c in t.columns if keep is not None and c.name not in keep]
        for c in t.columns:
            if keep is not None and c.name not in keep:
                continue
            tags = []
            if c.name == t.primary_key:
                tags.append("PK")
            if (ref := fks.get(f"{t.name}.{c.name}")) is not None:
                tags.append(f"FK -> {ref}")
            tag = f" [{', '.join(tags)}]" if tags else ""
            ex = f" e.g. {', '.join(map(str, c.examples))}" if c.examples else ""
            out.append(f"  {c.name} {c.type}{tag}: {c.description}{ex}")
        if others:
            out.append(f"  other columns: {', '.join(f'{c.name} ({c.type})' for c in others)}")
        out.append("")
    return "\n".join(out).rstrip()


def render_glossary(terms: list[GlossaryTerm]) -> str:
    lines = []
    for g in terms:
        syn = f" (aka {', '.join(g.synonyms)})" if g.synonyms else ""
        hint = f" SQL: {g.sql_hint}" if g.sql_hint else ""
        lines.append(f"- {g.term}{syn}: {g.definition}{hint}")
    return "\n".join(lines)


def render_relationships(catalog: Catalog, tables: set[str] | None = None) -> str:
    rels = [
        r for r in catalog.relationships
        if tables is None or (r.from_.split(".")[0] in tables and r.to.split(".")[0] in tables)
    ]
    return "\n".join(f"- {r.from_} = {r.to}" for r in rels)


class SchemaContextProvider(Protocol):
    mode: str

    def get_context(self, question: str, previous_sql: str | None = None) -> SchemaContext: ...


class FullSchemaProvider:
    """Phase 1 baseline: every table, relationship and glossary term."""

    mode = "full"

    def __init__(self, catalog: Catalog | None = None) -> None:
        self.catalog = catalog or load_catalog()
        self._text = self._build()

    def _build(self) -> str:
        c = self.catalog
        return (
            f"### Tables (PostgreSQL schema `{c.schema_name}`)\n{render_tables(c, c.tables)}\n\n"
            f"### Join keys\n{render_relationships(c)}\n\n"
            f"### Business glossary\n{render_glossary(c.glossary)}"
        )

    def get_context(self, question: str, previous_sql: str | None = None) -> SchemaContext:
        tables = sorted(self.catalog.table_names)
        return SchemaContext(mode=self.mode, text=self._text, tables=tables, allowed_tables=tables,
                             details={"approx_tokens": len(self._text) // 4})


@lru_cache
def get_full_provider() -> FullSchemaProvider:
    return FullSchemaProvider()


@lru_cache
def get_schema_provider() -> SchemaContextProvider:
    """SCHEMA_CONTEXT_MODE picks the provider. Graph RAG falls back to the full schema if the graph is unavailable
    (unless GRAPH_RAG_FALLBACK_FULL=false)."""
    settings = get_settings()
    if settings.schema_context_mode == "graph_rag":
        from app.rag.factory import create_graph_rag_provider

        try:
            return create_graph_rag_provider(settings)
        except Exception as e:  # noqa: BLE001 - any connection/config problem
            if not settings.graph_rag_fallback_full:
                raise
            logging.getLogger(__name__).warning("Graph RAG unavailable, using the full schema: %s", e)
            return FallbackFullProvider(reason=str(e))
    return get_full_provider()


class FallbackFullProvider(FullSchemaProvider):
    """Full schema, used because Graph RAG could not start. The reason shows up in every run trace."""

    def __init__(self, reason: str) -> None:
        super().__init__()
        self.reason = reason

    def get_context(self, question: str, previous_sql: str | None = None) -> SchemaContext:
        ctx = super().get_context(question, previous_sql)
        ctx.details["fallback_reason"] = f"Graph RAG unavailable: {self.reason}"
        return ctx
