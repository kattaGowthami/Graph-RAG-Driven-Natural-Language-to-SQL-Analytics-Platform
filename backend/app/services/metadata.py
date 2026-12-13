"""Business metadata (tables.yaml, glossary.yaml) and schema-context providers.

Phase 1 uses `FullSchemaProvider`: the whole schema + glossary goes into the SQL prompt.
Phase 2 adds a Graph RAG provider implementing the same `SchemaContextProvider` protocol.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Protocol

import yaml
from pydantic import BaseModel, Field

from app.config import get_settings


class ColumnMeta(BaseModel):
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


class Catalog(BaseModel):
    schema_name: str
    tables: list[TableMeta]
    relationships: list[Relationship]
    glossary: list[GlossaryTerm]

    @property
    def table_names(self) -> set[str]:
        return {t.name for t in self.tables}


class SchemaContext(BaseModel):
    mode: str
    text: str
    tables: list[str]


@lru_cache
def load_catalog(metadata_dir: Path | None = None) -> Catalog:
    d = metadata_dir or get_settings().metadata_dir
    tables_doc = yaml.safe_load((d / "tables.yaml").read_text(encoding="utf-8"))
    glossary_doc = yaml.safe_load((d / "glossary.yaml").read_text(encoding="utf-8"))
    return Catalog(
        schema_name=tables_doc["schema"],
        tables=[TableMeta.model_validate(t) for t in tables_doc["tables"]],
        relationships=[Relationship.model_validate(r) for r in tables_doc.get("relationships", [])],
        glossary=[GlossaryTerm.model_validate(g) for g in glossary_doc.get("terms", [])],
    )


def render_tables(catalog: Catalog, tables: list[TableMeta]) -> str:
    fks = {r.from_: r.to for r in catalog.relationships}
    out: list[str] = []
    for t in tables:
        out.append(f"TABLE {t.name} -- {t.description.strip()}")
        for c in t.columns:
            tags = []
            if c.name == t.primary_key:
                tags.append("PK")
            if (ref := fks.get(f"{t.name}.{c.name}")) is not None:
                tags.append(f"FK -> {ref}")
            tag = f" [{', '.join(tags)}]" if tags else ""
            ex = f" e.g. {', '.join(map(str, c.examples))}" if c.examples else ""
            out.append(f"  {c.name} {c.type}{tag}: {c.description}{ex}")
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

    def get_context(self, question: str) -> SchemaContext: ...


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

    def get_context(self, question: str) -> SchemaContext:
        return SchemaContext(mode=self.mode, text=self._text, tables=sorted(self.catalog.table_names))


@lru_cache
def get_schema_provider() -> SchemaContextProvider:
    mode = get_settings().schema_context_mode
    if mode == "graph_rag":
        raise NotImplementedError("Graph RAG schema retrieval is phase 2. Set SCHEMA_CONTEXT_MODE=full for now.")
    return FullSchemaProvider()
