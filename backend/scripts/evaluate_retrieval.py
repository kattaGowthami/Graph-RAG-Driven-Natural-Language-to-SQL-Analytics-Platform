"""Evaluate schema retrieval: does Graph RAG give the SQL agent the tables/columns it needs, with fewer tokens?

Usage:  uv run python scripts/evaluate_retrieval.py [--set tuning|holdout] [--no-db] [--out eval/results]

For every question in eval/questions.yaml (tuning set) or eval/questions_holdout.yaml (held-out set):
  1. run the gold SQL on the database (proves it is valid; skip with --no-db),
  2. derive the tables and columns it needs (sqlglot),
  3. ask each retrieval setup for a schema context and score it.

Setups: full schema (baseline), Graph RAG keyword-only, Graph RAG keyword + vector (if embeddings are configured).
Metrics:
  table recall      share of needed tables that were retrieved; "all tables" = every needed table retrieved
  table precision   share of retrieved tables that were needed
  column recall     share of needed columns described in full (the rest are still listed by name)
  tokens            approximate prompt size of the schema context (chars / 4)
No LLM is called, so this runs in seconds.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

import sqlglot
import yaml
from sqlglot import exp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import BACKEND_DIR, get_settings
from app.llm.embeddings import create_embedder
from app.rag.factory import build_graph, create_graph_store
from app.rag.graph_store import InMemoryGraphStore
from app.rag.retriever import GraphRAGSchemaProvider
from app.services.metadata import Catalog, FullSchemaProvider, load_catalog


def gold_refs(sql: str, catalog: Catalog) -> tuple[set[str], set[str]]:
    """Tables and `table.column`s a SQL query reads."""
    stmt = sqlglot.parse_one(sql, read="postgres")
    cols_by_table = {t.name: {c.name for c in t.columns} for t in catalog.tables}
    tables, alias = set(), {}
    for t in stmt.find_all(exp.Table):
        tables.add(t.name)
        alias[t.alias_or_name] = t.name
    columns: set[str] = set()
    for c in stmt.find_all(exp.Column):
        if c.table:
            tbl = alias.get(c.table, c.table)
            if c.name in cols_by_table.get(tbl, set()):
                columns.add(f"{tbl}.{c.name}")
        else:
            columns.update(f"{t}.{c.name}" for t in tables if c.name in cols_by_table.get(t, set()))
    return tables, columns


def score(ctx, gold_tables: set[str], gold_cols: set[str], catalog: Catalog) -> dict:
    retrieved = set(ctx.tables)
    if "columns" in ctx.details:
        detailed = {f"{t}.{c}" for t, cs in ctx.details["columns"].items() for c in cs}
    else:  # full schema: every column of every table is described
        detailed = {f"{t.name}.{c.name}" for t in catalog.tables for c in t.columns}
    hit = gold_tables & retrieved
    return {
        "tables": sorted(retrieved),
        "missing_tables": sorted(gold_tables - retrieved),
        "extra_tables": sorted(retrieved - gold_tables),
        "table_recall": len(hit) / len(gold_tables),
        "table_precision": len(hit) / len(retrieved) if retrieved else 0.0,
        "all_tables": gold_tables <= retrieved,
        "column_recall": len(gold_cols & detailed) / len(gold_cols) if gold_cols else 1.0,
        "missing_columns": sorted(c for c in gold_cols - detailed if c.split(".")[0] in retrieved),
        "tokens": len(ctx.text) // 4,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["tuning", "holdout"], default="tuning",
                    help="tuning = questions.yaml (used to tune the rules), holdout = questions_holdout.yaml")
    ap.add_argument("--no-db", action="store_true", help="don't execute the gold SQL")
    ap.add_argument("--out", type=Path, default=BACKEND_DIR / "eval" / "results")
    ap.add_argument("--store", choices=["configured", "memory"], default="configured",
                    help="memory = build an in-process graph instead of using Neo4j")
    args = ap.parse_args()

    s = get_settings()
    catalog = load_catalog()
    qfile = "questions.yaml" if args.set == "tuning" else "questions_holdout.yaml"
    questions = yaml.safe_load((BACKEND_DIR / "eval" / qfile).read_text())["questions"]

    if not args.no_db:
        from app.datasources import get_datasource

        ds = get_datasource()
        for q in questions:
            res = ds.run_readonly_query(q["sql"])
            if not res.rows:
                print(f"!! {q['id']}: gold SQL returned no rows")
        print(f"Gold SQL: all {len(questions)} queries executed on {ds.display_name}.")

    embedder = create_embedder(s)
    if args.store == "memory":
        store = InMemoryGraphStore()
        build_graph(store, catalog, embedder)
    else:
        store = create_graph_store(s)
    setups = {"full schema": FullSchemaProvider(catalog),
              "graph_rag keyword": GraphRAGSchemaProvider(store, catalog, s, embedder=None)}
    if embedder is not None:
        setups["graph_rag keyword+vector"] = GraphRAGSchemaProvider(store, catalog, s, embedder=embedder)

    results: dict[str, list[dict]] = {name: [] for name in setups}
    for q in questions:
        gold_tables, gold_cols = gold_refs(q["sql"], catalog)
        for name, provider in setups.items():
            r = score(provider.get_context(q["question"]), gold_tables, gold_cols, catalog)
            results[name].append({"id": q["id"], "question": q["question"], "gold_tables": sorted(gold_tables), **r})
    store.close()

    summary = {}
    for name, rows in results.items():
        summary[name] = {
            "all_tables_pct": round(100 * sum(r["all_tables"] for r in rows) / len(rows), 1),
            "table_recall": round(statistics.mean(r["table_recall"] for r in rows), 3),
            "table_precision": round(statistics.mean(r["table_precision"] for r in rows), 3),
            "column_recall": round(statistics.mean(r["column_recall"] for r in rows), 3),
            "avg_tokens": round(statistics.mean(r["tokens"] for r in rows)),
        }
    base = summary["full schema"]["avg_tokens"]
    lines = [f"# Schema retrieval evaluation: {args.set} set ({len(questions)} questions)", "",
             f"Store: {store.name} · embeddings: {getattr(embedder, 'label', 'none')} · "
             f"max_tables={s.graph_rag_max_tables} threshold={s.graph_rag_table_threshold} "
             f"columns_per_table={s.graph_rag_columns_per_table}", "",
             "| Setup | All needed tables | Table recall | Table precision | Column recall (described) "
             "| Avg tokens | Token reduction |", "|---|---|---|---|---|---|---|"]
    for name, m in summary.items():
        red = f"{100 * (1 - m['avg_tokens'] / base):.0f}%" if name != "full schema" else "-"
        lines.append(f"| {name} | {m['all_tables_pct']}% | {m['table_recall']} | {m['table_precision']} "
                     f"| {m['column_recall']} | {m['avg_tokens']} | {red} |")
    best = list(results)[-1]
    misses = [r for r in results[best] if not r["all_tables"] or r["missing_columns"]]
    if misses:
        lines += ["", f"## Misses ({best})", "", "| Question | Missing tables | Missing described columns |",
                  "|---|---|---|"]
        lines += [f"| {r['id']}: {r['question']} | {', '.join(r['missing_tables']) or '-'} "
                  f"| {', '.join(r['missing_columns']) or '-'} |" for r in misses]
    report = "\n".join(lines)
    print("\n" + report)

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (args.out / f"retrieval_{args.set}_latest.md").write_text(report + "\n")
    payload = {"summary": summary, "results": results}
    (args.out / f"retrieval_{args.set}_{stamp}.json").write_text(json.dumps(payload, indent=2))
    print(f"\nSaved {args.out / f'retrieval_{args.set}_latest.md'}")


if __name__ == "__main__":
    main()
