"""Learning loop: turn answers users rated 👍 into worked examples for the SQL agent.

Usage:
  uv run python scripts/add_feedback_examples.py            # show candidates (nothing is written)
  uv run python scripts/add_feedback_examples.py --write    # append them to metadata/examples.yaml
  uv run python scripts/build_knowledge_graph.py            # then rebuild the graph so they are used

Only successful runs with a thumbs-up and no thumbs-down are used, and questions already in examples.yaml (or in the
held-out evaluation set, to keep it fair) are skipped. Review the file before rebuilding: a thumbs-up means the user
liked the answer, not that the SQL is perfect.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import BACKEND_DIR
from app.db.app_db import session_scope
from app.db.models import Feedback, QueryRun


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="append to metadata/examples.yaml")
    args = ap.parse_args()

    path = BACKEND_DIR / "metadata" / "examples.yaml"
    known = {e["question"].strip().lower() for e in (yaml.safe_load(path.read_text()) or {}).get("examples", [])}
    holdout = yaml.safe_load((BACKEND_DIR / "eval" / "questions_holdout.yaml").read_text())["questions"]
    known |= {q["question"].strip().lower() for q in holdout}

    with session_scope() as db:
        runs = db.scalars(
            select(QueryRun).join(Feedback, Feedback.run_id == QueryRun.id)
            .where(QueryRun.status == "success", QueryRun.final_sql.is_not(None), Feedback.rating == 1)
            .order_by(QueryRun.started_at)
        ).unique().all()
        candidates = []
        for r in runs:
            q = r.question.strip()
            if q.lower() in known or any(f.rating == -1 for f in r.feedback):
                continue
            known.add(q.lower())
            candidates.append((q, r.final_sql.strip()))

    if not candidates:
        print("No new 👍 answers to add.")
        return
    for q, sql in candidates:
        print(f"\n- {q}\n  {' '.join(sql.split())}")
    if not args.write:
        print(f"\n{len(candidates)} candidate(s). Re-run with --write to add them.")
        return
    with path.open("a", encoding="utf-8") as f:
        for q, sql in candidates:
            f.write(f"  - question: {yaml.safe_dump(q, default_style=None).strip()}\n    sql: |\n")
            f.write("".join(f"      {line}\n" for line in sql.splitlines()))
    print(f"\nAdded {len(candidates)} example(s) to {path}. Now run: uv run python scripts/build_knowledge_graph.py")


if __name__ == "__main__":
    main()
