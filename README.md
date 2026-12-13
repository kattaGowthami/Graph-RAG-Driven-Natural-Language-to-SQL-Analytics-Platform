# Graph RAG–Driven Natural Language to SQL Analytics Platform

Ask a business question in plain English and get back the SQL, the result table, a chart and written insights.
The platform is a conversational analytics assistant for a **supply chain** dataset. A team of LLM agents built
with **LangGraph** runs on a local model through **Ollama**, so no API keys are needed. Schema retrieval is
designed to move from "send the whole schema" (phase 1) to **Graph RAG** retrieval (phase 2).

```
"Which carriers had the worst on-time delivery rate last quarter?"
        │
        ▼
  SQL Agent ──► validate (SELECT-only) ──► run on Postgres ──► fix and retry on error
        │
        ├──► Chart Agent    → chart spec (bar / line / pie / …) rendered with Recharts
        └──► Insight Agent  → summary, key findings, follow-up questions
```

> **New to the project?** Read the [documentation](docs/README.md): business overview, how it works, a guide to
> every file, setup and commands, and how to switch between Gemini, Claude, OpenAI, Groq and local models.
> To browse it as a website: `uvx --with mkdocs-material mkdocs serve -a localhost:8001`, then open http://localhost:8001.

## Features

- **Natural language → SQL** for PostgreSQL, with a self-correcting retry loop: database errors are fed back to the model.
- **Safe execution**: every query is parsed with `sqlglot`, only a single `SELECT` is allowed, only known tables can be
  used, and the query runs in a read-only transaction with a timeout and a row limit.
- **Automatic charts** and **LLM insights** generated in parallel.
- **Conversational**: follow-up questions use the earlier turns ("now break that down by region").
- **Chat history**: users can reopen earlier chats and keep asking questions; results, charts and insights are stored.
- **Feedback**: thumbs up or down plus a comment on every answer.
- **Three levels of observability**, all stored in Postgres:
  | Level | Table | What it records |
  |---|---|---|
  | User | `app.users`, `app.chat_sessions`, `app.messages`, `app.feedback` | who asked what, conversations, ratings |
  | Process | `app.query_runs` | one row per question: status, final SQL, retries, row count, latency, tokens |
  | Model / agent | `app.agent_steps` | one row per agent call: node, model, prompt, output, tokens, latency, errors |
- **Live progress** streamed to the UI over Server-Sent Events.

## Tech stack

| Layer | Choice |
|---|---|
| LLM | Any provider through a client factory: Ollama (local), OpenAI, Gemini, Anthropic, Groq, OpenRouter, any OpenAI-compatible API. Structured output follows Pydantic schemas |
| Orchestration | LangGraph |
| Backend | FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2 |
| Databases | Domain data in any SQLAlchemy database through a client factory (PostgreSQL, MySQL, SQLite, SQL Server, generic); app data in PostgreSQL `analytics_app` |
| SQL safety | sqlglot + read-only database role |
| Frontend | React, Vite, TypeScript, Recharts |
| Graph RAG (phase 2) | pgvector + NetworkX knowledge graph of tables, columns and glossary terms |

## Repository layout

```
.
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app factory
│   │   ├── config.py            # settings (pydantic-settings, reads .env)
│   │   ├── api/                 # routes: users, sessions, chat, runs, feedback, analytics, health
│   │   ├── llm/                 # model clients: base interface, providers, factory + per-agent router
│   │   ├── datasources/         # database clients: base interface, SQLAlchemy dialects, factory
│   │   ├── db/                  # app DB models + session (users, chats, logs, feedback)
│   │   ├── graph/               # LangGraph state, agent nodes, prompts, graph builder
│   │   ├── schemas/             # Pydantic API + agent output models
│   │   └── services/            # chat orchestration, metadata loader, SQL validator, run tracker
│   ├── metadata/                # tables.yaml (schema docs) + glossary.yaml (business terms)
│   ├── scripts/                 # generate_data.py, load_domain_data.py, init_app_db.py
│   ├── sql/                     # domain DDL
│   └── tests/
├── docs/                        # full documentation (start at docs/README.md)
├── data/                        # generated CSVs (git-ignored)
├── frontend/                    # React UI (Vite dev server on :3000)
├── notebooks/explore_postgres.ipynb  # browse both databases with pandas
└── scripts/setup_postgres.sh    # one-time local Postgres setup (needs sudo)
```

## Synthetic supply chain dataset

`backend/scripts/generate_data.py` writes 8 related tables to `data/` (fixed random seed, Jan 2024 – Nov 2026):

| Table | Rows | Columns | Description |
|---|---:|---:|---|
| `suppliers` | 60 | 10 | vendors, country, rating, lead time, payment terms |
| `products` | 400 | 13 | SKU catalogue: category, brand, cost, price, supplier |
| `warehouses` | 12 | 9 | locations, region, capacity |
| `customers` | 500 | 10 | segment, region, credit limit |
| `inventory` | 2,891 | 9 | stock on hand / reserved per product per warehouse |
| `invoices` | 13,384 | 15 | invoice headers: dates, status, totals, payments |
| `invoice_lines` | 49,855 | 7 | products, quantities and prices per invoice |
| `shipments` | 13,020 | 11 | carrier, mode, promised vs. delivered dates, freight cost |

Column descriptions live in `backend/metadata/tables.yaml`, and business terms (OTD, AR, stockout, gross margin, …)
in `backend/metadata/glossary.yaml`.

The data has patterns built in so there is something to find: Q4 seasonality, year-on-year growth, one carrier
that is often late, a warehouse with frequent stockouts, and overdue invoices.

## Getting started

### Prerequisites

- WSL2 Ubuntu (or any Linux/macOS)
- [uv](https://docs.astral.sh/uv/) for Python
- Node.js 20+ for the frontend (without sudo: unpack the nodejs.org tarball into `~/.local`)
- PostgreSQL 16+ (installed by the setup script below)
- [Ollama](https://ollama.com) for the local LLM

### 1. Postgres

```bash
sudo bash scripts/setup_postgres.sh
```

This installs PostgreSQL, starts it and creates:

- database `supply_chain` with schema `supply_chain`, owned by `sc_admin`, plus the read-only role `sc_reader` that the SQL agent uses
- database `analytics_app`, owned by `app_user`, for users, sessions and logs

### 2. Backend

```bash
cd backend
cp .env.example .env              # change passwords here if you changed them in the setup script
uv sync
uv run python scripts/generate_data.py      # writes ../data/*.csv
uv run python scripts/load_domain_data.py   # creates the domain tables and loads the CSVs
uv run python scripts/init_app_db.py        # creates the app schema/tables
uv run uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs · tests: `uv run pytest` (no Postgres or Ollama needed)

### 3. LLM (Ollama)

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5-coder:7b      # SQL agent
ollama pull qwen2.5:3b            # intent, chart and insight agents
```

The model for each agent is set in `.env` (`SQL_MODEL`, `CHART_MODEL`, `INSIGHT_MODEL`, `ROUTER_MODEL`).
On a machine with 8 GB of RAM, use **one** model for all four agents (e.g. `qwen2.5:3b` or `qwen2.5-coder:7b`):
two different models loaded at once can exhaust memory.

### 3b. Or use a hosted model (OpenAI, Gemini, Groq, …)

Model access goes through a factory (`app/llm/`). Every provider implements the same `LLMClient` interface, and
each agent can use its own provider and model. Set it in `backend/.env`:

```ini
LLM_PROVIDER=gemini                 # ollama | openai | gemini | anthropic | groq | openrouter | openai_compatible
GEMINI_API_KEY=your-key
ROUTER_MODEL=gemini-2.5-flash
SQL_MODEL=gemini-2.5-flash
CHART_MODEL=gemini-2.5-flash
INSIGHT_MODEL=gemini-2.5-flash

# Mix providers per agent if you like:
SQL_PROVIDER=openai
OPENAI_API_KEY=your-key
SQL_MODEL=gpt-4.1-mini
```

Restart the backend after changing `.env`. `GET /api/health` (and the LLM dot in the sidebar) reports each agent's
provider and model, and any setup problem such as a missing key or a model that isn't downloaded. Every agent step is
logged as `provider:model`, so the analytics page compares models side by side.

To add a provider, subclass `LangChainClient` (or `LLMClient`) in `app/llm/providers.py` and register it in
`app/llm/factory.py`.

### Using another database

Generated SQL runs through a database client factory (`app/datasources/`). The client is chosen from the URL's
scheme. It tells the agents which SQL dialect to write and validate, and runs every query read-only with a timeout
and a row cap.

| Database | `DOMAIN_READONLY_URL` | Read-only guard |
|---|---|---|
| PostgreSQL | `postgresql+psycopg://user:pass@host/db` | `SET TRANSACTION READ ONLY` + statement timeout |
| MySQL / MariaDB | `mysql+pymysql://user:pass@host/db` | session read-only + max execution time |
| SQLite | `sqlite:////path/to/file.db` | `PRAGMA query_only` |
| SQL Server | `mssql+pyodbc://user:pass@dsn` | read-only DB user (T-SQL dialect, `TOP n`) |
| Others (Snowflake, BigQuery, DuckDB, …) | any SQLAlchemy URL | read-only DB user; set `DOMAIN_DIALECT` |

Install the driver for non-Postgres databases (e.g. `uv add pymysql`), and update `backend/metadata/tables.yaml`
to describe your tables.

### 4. Frontend

```bash
cd frontend
npm install
npm run dev                       # http://localhost:3000 (proxies /api to the backend on :8000)
```

### 5. Explore the databases in a notebook

```bash
cd backend
uv sync --group notebook
uv run jupyter lab ../notebooks      # open explore_postgres.ipynb
```

The notebook reads the connection strings from `backend/.env`. It lists every table with its row and column counts,
shows columns and types, previews data, maps the foreign keys, runs example analyses, and queries the app database's
user, run, agent-step and feedback logs.

## API overview

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/users/login` | get or create a user by username |
| GET/POST | `/api/sessions` | list or create chat sessions |
| GET/PATCH/DELETE | `/api/sessions/{id}` | open (with messages and results), rename, delete |
| POST | `/api/chat/stream` | ask a question; streams progress events (SSE) and the final answer |
| POST | `/api/chat` | the same, without streaming |
| GET | `/api/runs/{id}` | process-level run with its agent steps (trace) |
| PUT | `/api/runs/{id}/feedback` | thumbs up/down with a comment |
| GET | `/api/analytics/overview`, `/api/analytics/agents`, `/api/analytics/me` | usage, quality and per-agent model stats |
| GET | `/api/health` | database and LLM status |

The current user is sent in the `X-User-Id` header. Login is username-only, which is fine for local use;
real authentication is a later step.

## Roadmap

- [x] Phase 1: agents with the full schema and glossary in the prompt
- [ ] Evaluation set (question → gold SQL) and a baseline accuracy/token report
- [ ] Phase 2: Graph RAG schema retrieval (knowledge graph + pgvector), compared with the baseline
- [ ] Human approval step before running SQL
- [ ] Authentication
