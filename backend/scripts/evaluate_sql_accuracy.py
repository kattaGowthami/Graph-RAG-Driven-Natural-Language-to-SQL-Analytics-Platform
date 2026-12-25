"""End-to-end SQL accuracy: does the SQL agent produce the right *answer*, with full schema vs Graph RAG?

Usage:
  uv run python scripts/evaluate_sql_accuracy.py --set holdout [--modes graph_rag] [--model qwen2.5-coder:7b]

For every question: run the agent's SQL path (schema context -> SQL agent -> validate -> execute, with retries),
then compare the rows it returned with the rows of the hand-written gold SQL.

Execution match (the usual text-to-SQL metric, "lenient" variant):
  same number of rows, and every column of the gold result appears in the predicted result with the same values
  (row order and column names ignored, numbers compared after rounding to 2 decimals). Extra predicted columns are
  allowed (e.g. an added count). A percentage given as 0-1 instead of 0-100 counts as wrong.

Uses the real LLM configured in backend/.env (or --model to use one Ollama model for the SQL agent).
Nothing is written to the app database. Results: eval/results/e2e_<set>_latest.md
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

import sqlglot
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import BACKEND_DIR, get_settings
from app.datasources import get_datasource
from app.graph.builder import build_graph
from app.graph.state import AgentDeps, AgentState
from app.llm.factory import AgentModelRouter
from app.services.metadata import FullSchemaProvider, load_catalog
from app.services.reference_date import get_as_of
from app.services.run_tracker import RunTracker
from app.services.sql_validator import pin_dates


class MemoryTracker(RunTracker):
    """Keeps agent steps in memory instead of writing them to the app database."""

    def __init__(self) -> None:
        super().__init__(uuid.uuid4())
        self.steps: list = []

    def _persist(self, step) -> None:
        self.steps.append(step)


def _norm(v):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, int | float):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return str(v).strip().lower()


def _same_values(a: list, b: list) -> bool:
    """Same multiset of values; numbers equal up to rounding (to 1 decimal, or 0.1% of the value)."""
    if all(isinstance(x, float) or x is None for x in a + b):
        key = lambda x: (x is None, x or 0.0)  # noqa: E731
        return all(x is None and y is None or (x is not None and y is not None and
                                                abs(x - y) <= max(0.051, 0.001 * abs(y)))
                   for x, y in zip(sorted(a, key=key), sorted(b, key=key), strict=True))
    return Counter(map(str, a)) == Counter(map(str, b))


def results_match(gold: list[dict], pred: list[dict]) -> bool:
    """Every gold column's values appear as some predicted column (row order and names ignored)."""
    if len(gold) != len(pred):
        return False
    if not gold:
        return True
    pred_cols = [[_norm(r.get(c)) for r in pred] for c in pred[0]]
    return all(any(_same_values([_norm(r.get(col)) for r in gold], pc) for pc in pred_cols) for col in gold[0])


def pin(sql: str, as_of) -> str:
    """Gold SQL must count relative dates from the same day as the app does."""
    if as_of is None:
        return sql
    return pin_dates(sqlglot.parse_one(sql, read="postgres"), as_of).sql(dialect="postgres")


def make_provider(mode: str, settings, catalog):
    if mode == "full":
        return FullSchemaProvider(catalog)
    from app.rag.factory import create_graph_rag_provider

    return create_graph_rag_provider(settings)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["tuning", "holdout"], default="holdout")
    ap.add_argument("--modes", nargs="+", choices=["full", "graph_rag"], default=["full", "graph_rag"])
    ap.add_argument("--model", help="Ollama model for the SQL agent (default: SQL_MODEL from .env)")
    ap.add_argument("--limit", type=int, help="only the first N questions")
    ap.add_argument("--only", nargs="+", metavar="ID", help="only these question ids, e.g. h13 h14")
    ap.add_argument("--out", type=Path, default=BACKEND_DIR / "eval" / "results")
    ap.add_argument("--rescore", type=Path, help="re-check a saved results .json (re-runs its SQL, no LLM)")
    args = ap.parse_args()
    if args.rescore:
        rescore(args.rescore)
        return

    base = get_settings()
    overrides = {"sql_provider": "ollama", "sql_model": args.model} if args.model else {}
    settings = base.model_copy(update=overrides)
    catalog = load_catalog()
    qfile = "questions.yaml" if args.set == "tuning" else "questions_holdout.yaml"
    questions = yaml.safe_load((BACKEND_DIR / "eval" / qfile).read_text())["questions"][: args.limit]
    if args.only:
        questions = [q for q in questions if q["id"] in args.only]
    ds = get_datasource()
    as_of = get_as_of(settings, ds)
    gold_rows = {q["id"]: ds.run_readonly_query(pin(q["sql"], as_of)).rows for q in questions}
    llm = AgentModelRouter(settings)
    graph = build_graph(sql_only=True)
    model_label = llm.describe("sql")
    print(f"SQL agent model: {model_label} · {len(questions)} questions · modes: {', '.join(args.modes)}", flush=True)

    results: dict[str, list[dict]] = {}
    for mode in args.modes:
        provider = make_provider(mode, settings, catalog)
        rows_out = []
        for q in questions:
            tracker = MemoryTracker()
            deps = AgentDeps(llm=llm, datasource=ds, tracker=tracker, schema_provider=provider, settings=settings,
                             as_of=as_of)
            start = time.perf_counter()
            final = graph.invoke(AgentState(run_id=str(tracker.run_id), question=q["question"]),
                                 config={"configurable": {"deps": deps}, "recursion_limit": 40})
            secs = time.perf_counter() - start
            pred = final["result"].rows if final.get("result") else None
            ok = pred is not None and results_match(gold_rows[q["id"]], pred)
            sql_steps = [s for s in tracker.steps if s.agent == "sql"]
            rows_out.append({
                "id": q["id"], "question": q["question"], "correct": ok, "ran": pred is not None,
                "attempts": final.get("attempts", 0), "seconds": round(secs, 1),
                "sql_prompt_tokens": sql_steps[0].prompt_tokens if sql_steps else None,
                "sql": final.get("validated_sql") or final.get("candidate_sql"),
                "error": final.get("error"),
            })
            print(f"  [{mode}] {q['id']} {'OK ' if ok else 'BAD'} {secs:5.1f}s {q['question']}", flush=True)
        results[mode] = rows_out

    report = render_report(results, args.set, model_label)
    print("\n" + report)
    args.out.mkdir(parents=True, exist_ok=True)
    safe = model_label.replace(":", "_").replace("/", "_")
    (args.out / f"e2e_{args.set}_{safe}_latest.md").write_text(report + "\n")
    (args.out / f"e2e_{args.set}_{safe}_{datetime.now():%Y%m%d-%H%M%S}.json").write_text(
        json.dumps(results, indent=2, default=str))


def render_report(results: dict[str, list[dict]], set_name: str, model_label: str) -> str:
    rows0 = next(iter(results.values()))
    lines = [f"# End-to-end SQL accuracy: {set_name} set ({len(rows0)} questions)", "",
             f"SQL agent: {model_label} · scored {datetime.now():%Y-%m-%d %H:%M}", "",
             "| Schema context | Correct answers | SQL ran | Avg attempts | Avg SQL prompt tokens | Avg seconds |",
             "|---|---|---|---|---|---|"]
    for mode, rows in results.items():
        toks = [r["sql_prompt_tokens"] for r in rows if r["sql_prompt_tokens"]]
        lines.append(
            f"| {mode} | {sum(r['correct'] for r in rows)}/{len(rows)} "
            f"({100 * sum(r['correct'] for r in rows) / len(rows):.0f}%) | {sum(r['ran'] for r in rows)}/{len(rows)} "
            f"| {statistics.mean(r['attempts'] for r in rows):.2f} | {statistics.mean(toks) if toks else 0:.0f} "
            f"| {statistics.mean(r['seconds'] for r in rows):.0f} |")
    lines += ["", "| Question | " + " | ".join(results) + " |", "|---|" + "---|" * len(results)]
    for i, r0 in enumerate(rows0):
        marks = " | ".join("✅" if results[m][i]["correct"] else ("❌" if results[m][i]["ran"] else "💥")
                           for m in results)
        lines.append(f"| {r0['id']}: {r0['question']} | {marks} |")
    lines += ["", "✅ correct · ❌ ran but wrong answer · 💥 no working SQL"]
    return "\n".join(lines)


def rescore(path: Path) -> None:
    """Re-run the saved predicted SQL and gold SQL and compare again (e.g. after improving the comparison)."""
    data = json.loads(path.read_text())
    ds = get_datasource()
    as_of = get_as_of(get_settings(), ds)
    gold = {}
    for f in ("questions.yaml", "questions_holdout.yaml"):
        gold |= {q["id"]: q["sql"] for q in yaml.safe_load((BACKEND_DIR / "eval" / f).read_text())["questions"]}
    for mode, rows in data.items():
        for r in rows:
            if r["ran"] and r["sql"]:
                r["correct"] = results_match(ds.run_readonly_query(pin(gold[r["id"]], as_of)).rows,
                                             ds.run_readonly_query(r["sql"]).rows)
        print(f"{mode}: {sum(r['correct'] for r in rows)}/{len(rows)} correct")
    path.write_text(json.dumps(data, indent=2, default=str))
    # file name: e2e_{set}_{provider}_{model}_{stamp}.json -> rewrite the matching _latest.md
    stem = path.stem.rsplit("_", 1)[0]
    _, set_name, model = stem.split("_", 2)
    provider, _, name = model.partition("_")
    base, sep, tag = name.rpartition("_")  # qwen2.5_3b -> qwen2.5:3b (best effort)
    label = f"{provider}:{base}:{tag}" if sep else f"{provider}:{name}"
    (path.parent / f"{stem}_latest.md").write_text(render_report(data, set_name, label) + "\n")


if __name__ == "__main__":
    main()
