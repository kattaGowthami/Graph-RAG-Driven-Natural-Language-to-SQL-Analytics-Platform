# Graph RAG–Driven Natural Language to SQL Analytics Platform

[![CI](https://github.com/kattaGowthami/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/kattaGowthami/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-website-blue)](https://kattagowthami.github.io/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Python](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-agents-1C3C3C)
![React](https://img.shields.io/badge/React-TypeScript-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)

**Ask a business question in plain English and get back the SQL, the result table, a chart and written insights,
streamed live as each agent finishes.**

A conversational analytics assistant for a supply chain dataset. A team of **LangGraph** agents writes SQL, checks
it, runs it read-only, repairs its own errors, then charts and explains the result. It works with **any LLM**
(local Ollama models, OpenAI, Gemini, Claude, Groq, OpenRouter) and **any SQL database**, through pluggable client
factories. Every question, agent call and piece of feedback is logged at user, process and model level.
**Graph RAG** schema retrieval (Neo4j knowledge graph of tables, columns, glossary terms and values) sends the SQL agent only what each question needs: **~75–80% fewer schema tokens with every needed table retrieved** on 48 evaluation questions, including a held-out set ([details](docs/07-graph-rag.md)).
End-to-end accuracy depends on the model: the small local `qwen2.5:3b` answers about half of the 14 held-out questions
correctly ([results](docs/05-configuration-and-models.md)).

📖 **[Documentation website](https://kattagowthami.github.io/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/)**:
business overview, architecture, a guide to every file, setup, and model configuration
(also in [`docs/`](docs/README.md)).

<!-- Screenshots: save PNGs/GIFs in docs/images/ and uncomment this block.
| Chat with streamed answer | Agent trace | Analytics |
|---|---|---|
| ![Chat](docs/images/chat.png) | ![Trace](docs/images/trace.png) | ![Analytics](docs/images/analytics.png) |
-->

## Architecture

```mermaid
flowchart LR
    UI["React UI<br/>chat · charts · feedback"] -- "HTTP + SSE stream" --> API["FastAPI"]
    API --> G

    subgraph G["LangGraph agent pipeline"]
        direction TB
        R["Router agent<br/>intent + follow-up rewrite"] --> S["Schema context<br/>full schema → Graph RAG"]
        S --> Q["SQL agent"]
        Q --> V{"Validate<br/>sqlglot, SELECT-only"}
        V -- "invalid: retry with error" --> Q
        V -- ok --> X["Execute<br/>read-only, timeout"]
        X -- "DB error: retry" --> Q
        X --> C["Chart agent"]
        X --> I["Insight agent"]
    end

    Q & R & C & I -. "LLM client factory" .-> LLM[("Ollama · OpenAI · Gemini<br/>Claude · Groq · OpenRouter")]
    X -. "DB client factory" .-> DB[("Domain DB<br/>Postgres · MySQL · SQLite · …")]
    API --> LOG[("App DB: users, chats,<br/>runs, agent steps, feedback")]
```

## Design decisions

| Decision | Why |
|---|---|
| **Small single-purpose agents with Pydantic outputs**, wired by a LangGraph state machine | each output is validated; retries, parallelism and routing are plain code, not prompt tricks |
| **Self-correcting SQL loop** | database and validation errors go back to the SQL agent (up to 3 attempts) |
| **Two safety layers**: `sqlglot` static checks + a read-only DB role and transaction | a question can never modify data, even if one layer fails |
| **Data changes need a second person** | the agent only proposes; an admin sees the exact rows before and after, may edit the SQL, and approves. A separate database role applies it ([how](docs/09-accounts-and-approvals.md)) |
| **Chart agent returns a chart spec, not code** | safe to render, checked against the real columns, consistent styling; rules fall back when the LLM picks badly |
| **Skip the LLM when it adds nothing** (empty results, single values) | faster answers and fewer tokens |
| **Client factories for models and databases** | switch provider or database in `.env`; mix providers per agent |
| **Results streamed per agent (SSE)** | the table appears as soon as SQL runs; chart and insights follow |
| **Logging at user / process / model level** | traces, analytics, model comparison, and an evaluation set from feedback |
| **Schema retrieval behind one interface** | Graph RAG replaces one node; the full-schema run is the measured baseline |

## Features

The full list is on the [features page](docs/features.md).


- **Natural language → SQL** for any SQL database, with a self-correcting retry loop: database errors are fed back to the model.
- **Safe execution**: every query is parsed with `sqlglot`, only a single `SELECT` is allowed, only known tables can be
  used, and the query runs in a read-only transaction with a timeout and a row limit.
- **Data changes with human approval**: editors ask in plain English, an admin reviews, edits, approves or rejects; every step is logged ([how](docs/09-accounts-and-approvals.md)).
- **Asks instead of guessing** when a message is vague or a change has no value.
- **Login and roles** (viewer, editor, admin) with hashed passwords and signed tokens.
- **Automatic charts** and **LLM insights** generated in parallel.
- **Explanations you can trust**: facts are computed in Python, every number the model writes is checked against the data (one automatic retry, then flagged), and the assumptions behind each answer are read from the SQL and shown ([how](docs/08-explanations.md)).
- **Graph RAG schema retrieval**: a Neo4j knowledge graph of tables, columns, glossary terms, values and worked examples picks only what each question needs: about 75–80% fewer schema tokens with every needed table found on 48 test questions ([how](docs/07-graph-rag.md)).
- **Conversational**: follow-up questions use the earlier turns ("now break that down by region"), and questions *about* an answer ("why is RapidRoute so low?", "explain this chart") are answered from that result without re-querying.
- **Chat history**: users can reopen earlier chats and keep asking questions; results, charts and insights are stored.
- **Feedback**: thumbs up or down plus a comment on every answer.
- **Three levels of observability**, all stored in Postgres:
  | Level | Table | What it records |
  |---|---|---|
  | User | `app.users`, `app.chat_sessions`, `app.messages`, `app.feedback` | who asked what, conversations, ratings |
  | Process | `app.query_runs` | one row per question: status, final SQL, retries, row count, latency, tokens |
  | Model / agent | `app.agent_steps` | one row per agent call: node, model, prompt, output, tokens, latency, errors |
- **Live streaming** over Server-Sent Events: progress steps, then the table, chart and insights as each is ready.
- **Any LLM, any database**: pluggable model clients (Ollama, OpenAI, Gemini, Claude, Groq, OpenRouter, OpenAI-compatible) and database clients (Postgres, MySQL, SQLite, SQL Server, …).

## Tech stack

| Layer | Choice |
|---|---|
| LLM | Any provider through a client factory: Ollama (local), OpenAI, Gemini, Anthropic, Groq, OpenRouter, any OpenAI-compatible API. Structured output follows Pydantic schemas |
| Orchestration | LangGraph |
| Backend | FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2 |
| Databases | Domain data in any SQLAlchemy database through a client factory (PostgreSQL, MySQL, SQLite, SQL Server, generic); app data in PostgreSQL `analytics_app` |
| SQL safety | sqlglot + read-only database role |
| Frontend | React, Vite, TypeScript, Recharts |
| Graph RAG | Neo4j (Aura) knowledge graph of tables, columns, glossary terms and values; full-text + vector search (nomic-embed-text via Ollama, or OpenAI/Gemini embeddings); shortest-path join completion |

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
└── scripts/                     # setup_postgres.sh (one-time setup), setup_data_changes.sh (data changes); need sudo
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

### Docker and deployment

Separate images for the backend (`backend/Dockerfile`) and the frontend (`frontend/Dockerfile`, nginx), plus `docker-compose.yml` to run Postgres + backend + frontend together:

```bash
docker compose up --build -d     # then http://localhost:3000
```

Free cloud deployment (Neon Postgres + Render + Gemini) is described step by step in [docs/06-deployment.md](docs/06-deployment.md).

## API overview

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/signup`, `/api/auth/login`, `/api/auth/password` | accounts; returns a login token |
| GET/PATCH | `/api/users`, `/api/users/{id}/role` | list users and set roles (admin) |
| GET | `/api/changes`, `/api/changes/{id}` | data change requests |
| PUT/POST | `/api/changes/{id}/sql`, `/approve`, `/reject`, `/cancel` | review a data change |
| GET/POST | `/api/sessions` | list or create chat sessions |
| GET/PATCH/DELETE | `/api/sessions/{id}` | open (with messages and results), rename, delete |
| POST | `/api/chat/stream` | ask a question; streams progress events (SSE) and the final answer |
| POST | `/api/chat` | the same, without streaming |
| GET | `/api/runs/{id}` | process-level run with its agent steps (trace) |
| PUT | `/api/runs/{id}/feedback` | thumbs up/down with a comment |
| GET | `/api/analytics/overview`, `/api/analytics/agents`, `/api/analytics/me` | usage, quality and per-agent model stats |
| GET | `/api/health` | database and LLM status |

Send the login token as `Authorization: Bearer <token>`.

## Roadmap

- [x] Phase 1: agents with the full schema and glossary in the prompt
- [x] CI (GitHub Actions), documentation website, multi-provider LLMs, any-database clients, streaming results
- [x] Graph RAG schema retrieval (Neo4j knowledge graph, hybrid keyword + vector search, join-path completion)
- [x] Retrieval evaluation set (48 questions with gold SQL, tuning + held-out) and token report
- [x] End-to-end SQL accuracy script (full schema vs Graph RAG, any model)
- [x] Answer questions about a previous result (explain the chart/table) without re-querying
- [x] Verified explanations: facts engine, number check with retry, assumptions
- [x] Few-shot worked examples from the knowledge graph, growing from 👍 feedback
- [ ] End-to-end accuracy with a hosted model (Gemini / Groq free tier)
- [x] Human approval for data changes, with roles and an audit log
- [x] Authentication (passwords, signed tokens, viewer / editor / admin)
- [x] Clarifying questions

## License

[MIT](LICENSE)
