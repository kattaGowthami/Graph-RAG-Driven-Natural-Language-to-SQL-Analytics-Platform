#!/usr/bin/env bash
# One-time local PostgreSQL setup for WSL/Ubuntu.
#   sudo bash scripts/setup_postgres.sh
# Creates two databases on the same server:
#   supply_chain   domain data   (owner sc_admin, read-only role sc_reader for the SQL agent)
#   analytics_app  app data      (owner app_user: users, sessions, messages, runs, agent steps, feedback)
# Change the passwords here AND in backend/.env if you like. Safe to re-run.
set -euo pipefail

SC_ADMIN_PASS="${SC_ADMIN_PASS:-sc_admin_pass}"
SC_READER_PASS="${SC_READER_PASS:-sc_reader_pass}"
APP_PASS="${APP_PASS:-app_pass}"

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0" >&2
  exit 1
fi

if ! command -v psql >/dev/null 2>&1; then
  echo ">> Installing PostgreSQL"
  apt-get update -y
  apt-get install -y postgresql postgresql-contrib
fi

PG_MAJOR="$(psql --version | grep -oE '[0-9]+' | head -1)"
echo ">> PostgreSQL major version: ${PG_MAJOR}"
# pgvector is needed for phase 2 (Graph RAG). Not fatal if the package is unavailable.
apt-get install -y "postgresql-${PG_MAJOR}-pgvector" || echo "!! pgvector package not found; install it later for phase 2"

echo ">> Starting PostgreSQL"
if pidof systemd >/dev/null 2>&1 && systemctl list-units >/dev/null 2>&1; then
  systemctl enable --now postgresql
else
  service postgresql start
fi

for _ in $(seq 1 20); do
  sudo -u postgres pg_isready -q && break
  sleep 1
done

echo ">> Creating roles and databases"
sudo -u postgres psql -v ON_ERROR_STOP=1 <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sc_admin') THEN
    CREATE ROLE sc_admin LOGIN PASSWORD '${SC_ADMIN_PASS}';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sc_reader') THEN
    CREATE ROLE sc_reader LOGIN PASSWORD '${SC_READER_PASS}';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user') THEN
    CREATE ROLE app_user LOGIN PASSWORD '${APP_PASS}';
  END IF;
END
\$\$;
ALTER ROLE sc_reader SET default_transaction_read_only = on;
ALTER ROLE sc_reader SET statement_timeout = '30s';
SELECT 'CREATE DATABASE supply_chain OWNER sc_admin'
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'supply_chain')\gexec
SELECT 'CREATE DATABASE analytics_app OWNER app_user'
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'analytics_app')\gexec
SQL

sudo -u postgres psql -v ON_ERROR_STOP=1 -d supply_chain <<SQL
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE supply_chain TO sc_reader;
CREATE EXTENSION IF NOT EXISTS vector;
SQL
sudo -u postgres psql -v ON_ERROR_STOP=1 -d analytics_app -c "CREATE EXTENSION IF NOT EXISTS vector;" \
  || echo "!! vector extension not created in analytics_app (ok for phase 1)"

echo
echo "Done. Next:"
echo "  cd backend && cp .env.example .env && uv sync"
echo "  uv run python scripts/generate_data.py"
echo "  uv run python scripts/load_domain_data.py"
echo "  uv run python scripts/init_app_db.py"
