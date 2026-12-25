#!/bin/bash
# Runs once, the first time the Postgres container starts with an empty volume.
# Creates the same roles and databases as scripts/setup_postgres.sh does for a local install.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<SQL
CREATE ROLE sc_admin  LOGIN PASSWORD '${SC_ADMIN_PASS}';
CREATE ROLE sc_reader LOGIN PASSWORD '${SC_READER_PASS}';
CREATE ROLE sc_writer LOGIN PASSWORD '${SC_WRITER_PASS}';
CREATE ROLE app_user  LOGIN PASSWORD '${APP_PASS}';
ALTER ROLE sc_reader SET default_transaction_read_only = on;
ALTER ROLE sc_reader SET statement_timeout = '30s';
CREATE DATABASE supply_chain  OWNER sc_admin;
CREATE DATABASE analytics_app OWNER app_user;
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" -d supply_chain <<SQL
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE supply_chain TO sc_reader, sc_writer;
CREATE EXTENSION IF NOT EXISTS vector;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" -d analytics_app -c "CREATE EXTENSION IF NOT EXISTS vector;"
