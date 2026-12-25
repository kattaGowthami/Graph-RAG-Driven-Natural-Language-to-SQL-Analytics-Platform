"""Create the supply_chain schema and bulk-load the CSVs from data/ with COPY.

Usage:  uv run python scripts/load_domain_data.py [--data ../data]
Runs as the domain admin role (DOMAIN_ADMIN_URL) and grants read-only access to the reader role.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import psycopg
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import BACKEND_DIR, get_settings

LOAD_ORDER = ["suppliers", "products", "warehouses", "customers", "inventory", "invoices", "invoice_lines",
              "shipments"]


def to_psycopg_dsn(sqlalchemy_url: str) -> str:
    return make_url(sqlalchemy_url).set(drivername="postgresql").render_as_string(hide_password=False)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=BACKEND_DIR.parent / "data")
    args = parser.parse_args()
    s = get_settings()

    missing = [t for t in LOAD_ORDER if not (args.data / f"{t}.csv").exists()]
    if missing:
        sys.exit(f"Missing CSVs in {args.data}: {missing}. Run scripts/generate_data.py first.")

    reader_role = make_url(s.domain_readonly_url).username
    ddl = (BACKEND_DIR / "sql" / "domain_schema.sql").read_text(encoding="utf-8")

    with psycopg.connect(to_psycopg_dsn(s.domain_admin_url)) as conn, conn.cursor() as cur:
        print("Creating schema", s.domain_schema)
        cur.execute(ddl)
        for table in LOAD_ORDER:
            path = args.data / f"{table}.csv"
            with path.open(encoding="utf-8") as f:
                header = next(csv.reader(f))
            cols = ", ".join(header)
            with cur.copy(f"COPY {s.domain_schema}.{table} ({cols}) FROM STDIN WITH (FORMAT csv, HEADER true)") as cp, \
                    path.open("rb") as f:
                while chunk := f.read(1 << 16):
                    cp.write(chunk)
            cur.execute(f"SELECT count(*) FROM {s.domain_schema}.{table}")
            print(f"  {table:<15} {cur.fetchone()[0]:>7,} rows")

        if s.domain_write_url:  # role that applies approved data changes: rows only, no table changes
            writer_role = make_url(s.domain_write_url).username
            print(f"Granting row changes to {writer_role}")
            cur.execute(f"GRANT USAGE ON SCHEMA {s.domain_schema} TO {writer_role}")
            cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {s.domain_schema} "
                        f"TO {writer_role}")

        print(f"Granting read-only access to {reader_role}")
        cur.execute(f"GRANT USAGE ON SCHEMA {s.domain_schema} TO {reader_role}")
        cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {s.domain_schema} TO {reader_role}")
        cur.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s.domain_schema} GRANT SELECT ON TABLES TO {reader_role}")
        conn.commit()
        conn.autocommit = True
        cur.execute("ANALYZE")
    print("Domain data loaded.")


if __name__ == "__main__":
    main()
