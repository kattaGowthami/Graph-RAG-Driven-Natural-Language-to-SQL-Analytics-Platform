#!/usr/bin/env bash
# Turn on data changes with human approval for a local PostgreSQL. Run as your normal user from anywhere:
#   bash scripts/setup_data_changes.sh
# Creates the role sc_writer (may change rows in supply_chain, cannot create/alter/drop tables) with a random password
# and saves its connection in backend/.env as DOMAIN_WRITE_URL (plus an AUTH_SECRET if there is none). Asks for your sudo password. Safe to re-run.
set -euo pipefail

ENV_FILE="$(cd "$(dirname "$0")/.." && pwd)/backend/.env"
[[ -f "$ENV_FILE" ]] || { echo "backend/.env not found. Run: cp backend/.env.example backend/.env" >&2; exit 1; }
PASS="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"

sudo -u postgres psql -q -v ON_ERROR_STOP=1 -d supply_chain <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sc_writer') THEN
    CREATE ROLE sc_writer LOGIN;
  END IF;
END
\$\$;
ALTER ROLE sc_writer PASSWORD '${PASS}';
GRANT CONNECT ON DATABASE supply_chain TO sc_writer;
GRANT USAGE ON SCHEMA supply_chain TO sc_writer;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA supply_chain TO sc_writer;
SQL

URL="postgresql+psycopg://sc_writer:${PASS}@localhost:5432/supply_chain"
if grep -q '^DOMAIN_WRITE_URL=' "$ENV_FILE"; then
  sed -i "s|^DOMAIN_WRITE_URL=.*|DOMAIN_WRITE_URL=${URL}|" "$ENV_FILE"
else
  printf '\nDOMAIN_WRITE_URL=%s\n' "$URL" >> "$ENV_FILE"
fi
# A fixed key for login tokens, so people stay logged in when the backend restarts.
if ! grep -qE '^AUTH_SECRET=[^[:space:]#]' "$ENV_FILE"; then
  sed -i '/^AUTH_SECRET=/d' "$ENV_FILE"
  printf 'AUTH_SECRET=%s\n' "$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" >> "$ENV_FILE"
fi
echo "Done. DOMAIN_WRITE_URL and AUTH_SECRET are saved in backend/.env. Restart the backend."
