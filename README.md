# Sift

### Graph RAG–Driven Natural Language to SQL Analytics Platform

[![CI](https://github.com/kattaGowthami/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/kattaGowthami/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-website-blue)](https://kattagowthami.github.io/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Python](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-agents-1C3C3C)
![React](https://img.shields.io/badge/React-TypeScript-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)

**Your data already has the answer. Sift finds it.**

Most company data sits in big databases that only people who know SQL can use. With Sift, anyone can just ask. Type a
question in plain English, and a team of AI agents finds the right tables, writes the SQL, runs it safely, draws the
chart and explains the result. You can open every step and check it.

It is made for any subject: sales, health, finance, logistics and more. Supply chain data is included so you can try it
right away, and you can [connect your own database](docs/05-configuration-and-models.md#using-a-different-database-for-the-data).

📖 **[Read the documentation](https://kattagowthami.github.io/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/)** ·
[Quick start](#quick-start) · [How it works](#how-it-works) · [Results](#results) · [All features](docs/features.md)

![How Sift answers a question: understand it, find the tables with a knowledge graph, write SQL, check and run it, then explain the result with a chart](docs/images/architecture.svg)

## See it

| Every question becomes a report | The agents' progress, live |
|---|---|
| ![A report: chart on the left, checked explanation on the right](docs/images/report.png) | ![The table is ready while the chart and explanation are still being made](docs/images/live.png) |
| **One box to ask in** | **From a heap of data to an answer** |
| ![Start page with one question box and four questions to try](docs/images/home.png) | ![Login page: a heap of numbers turning into a clear answer](docs/images/login.png) |
| **An admin approves every data change** | **Every step can be opened** |
| ![A data change with the old and new value, the SQL and the approve button](docs/images/approve.png) | ![The steps of one answer with the tables Graph RAG picked](docs/images/trace.png) |

[More screens](docs/features.md#screens)

## What makes it different

| | |
|---|---|
| 🧠 **Graph RAG** | A Neo4j knowledge graph finds only the tables, columns and business terms a question needs, so prompts are about 75–80% smaller. |
| 🔁 **Fixes its own SQL** | Errors go back to the SQL agent, up to 3 attempts. |
| ✅ **Checked explanations** | Python computes the facts, and every number the model writes is checked against the data. |
| 🔒 **Safe by design** | Questions are read-only, by a code check and by a read-only database role. |
| 👥 **Approved data changes** | Editors ask for a change; a second person sees the exact rows before and after, and approves it. |
| 🔌 **Any model, any database** | Ollama, OpenAI, Gemini, Claude, Groq or OpenRouter; Postgres, MySQL, SQLite or SQL Server. |
| 🕘 **Remembers past questions** | Ask "what did we find about late carriers last week?" and it finds your old answer by meaning, with its date. |
| 🔍 **Nothing hidden** | Every agent step is saved with its prompt, output, tokens and time, and shown in the app. |

## How it works

1. **Understand.** The router works out what you want. It also handles follow-ups ("now only 2025"), questions about an
   earlier answer, and greetings.
2. **Find tables.** Graph RAG searches a Neo4j map of the database and picks only the tables, columns and business terms
   this question needs. ([guide](docs/07-graph-rag.md))
3. **Write SQL.** The SQL agent writes one query.
4. **Check and run.** The query must pass a safety check, then runs with read-only access. If it fails, the error goes
   back to step 3, up to 3 attempts in total. ([guide](docs/02-how-it-works.md#safety-why-the-agent-cant-damage-the-database))
5. **Explain.** One agent picks the chart while another writes the explanation, and every number in it is checked
   against the data. ([guide](docs/08-explanations.md))

**Changing data** takes a different path. The agent only prepares the change and shows the rows before and after. Nothing
is saved until an admin approves it. ([guide](docs/09-accounts-and-approvals.md))

[Detailed diagram of every step](docs/02-how-it-works.md#what-happens-when-you-ask-a-question)

## Results

| Measured on | Result |
|---|---|
| Finding the right tables (48 questions, 14 of them held out) | **every needed table found**, with 76–78% fewer schema tokens |
| Correct final answers, small local model `qwen2.5:3b` (14 held-out questions) | **7 of 14** with the full schema, **6 of 14** with Graph RAG |

Graph RAG saves tokens; with this small model it doesn't improve accuracy. A stronger model has not been measured yet.
[Retrieval results](docs/07-graph-rag.md#results) · [Model results](docs/05-configuration-and-models.md)

## Quick start

You need Linux, macOS or WSL2, [uv](https://docs.astral.sh/uv/), Node.js 20+ and [Ollama](https://ollama.com) (or an API
key for a hosted model). The Postgres script is for Ubuntu/Debian.

```bash
# 1. Databases (installs PostgreSQL and creates both databases)
sudo bash scripts/setup_postgres.sh

# 2. Backend
cd backend
cp .env.example .env
uv sync
uv run python scripts/generate_data.py      # makes the sample data
uv run python scripts/load_domain_data.py   # loads it
uv run python scripts/init_app_db.py        # creates the app tables

# 3. A local model. In .env, set ROUTER_MODEL, SQL_MODEL, CHART_MODEL and INSIGHT_MODEL to qwen2.5:3b
ollama pull qwen2.5:3b

# 4. Start the backend
uv run uvicorn app.main:app --reload --port 8000
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev      # open http://localhost:3000
```

| I want to… | Read |
|---|---|
| fix a setup problem or see every command | [Setup and commands](docs/04-setup-and-commands.md) |
| use Gemini, OpenAI, Claude, Groq or another database | [Configuration and models](docs/05-configuration-and-models.md) |
| turn on Graph RAG | [Graph RAG](docs/07-graph-rag.md#how-to-use-it) |
| turn on data changes and make the first admin | [Accounts and approvals](docs/09-accounts-and-approvals.md#set-it-up) |
| run it with Docker, or put it online for free | [Docker and deployment](docs/06-deployment.md) |

Tests: `cd backend && uv run pytest`

## The sample data

The app is not tied to one subject; this is only the data it comes with. A made-up US distributor, Jan 2024 – Nov 2026, with patterns to discover: a carrier that is often late, a warehouse that
keeps running out of stock, holiday peaks and overdue invoices.

```mermaid
erDiagram
    suppliers ||--o{ products : supplies
    products ||--o{ inventory : "is stocked as"
    warehouses ||--o{ inventory : stores
    customers ||--o{ invoices : "is billed by"
    warehouses ||--o{ invoices : fulfils
    invoices ||--o{ invoice_lines : contains
    products ||--o{ invoice_lines : "is sold on"
    invoices ||--o{ shipments : "is delivered by"
    warehouses ||--o{ shipments : sends
```

[What every table and business term means](docs/01-business-overview.md).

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
| **Logging at user / process / model level** | traces, analytics and model comparison |
| **Schema retrieval behind one interface** | Graph RAG replaces one node; the full-schema run is the measured baseline |

## Project layout

```
backend/
  app/graph/         the agents and how they connect (LangGraph)
  app/rag/           knowledge graph and retrieval (Graph RAG)
  app/llm/           model clients (Ollama, OpenAI, Gemini, ...)
  app/datasources/   database clients, and the only code that can change data
  app/services/      SQL checks, number checks, approvals, login
  app/api/           HTTP endpoints
  metadata/          what the database is about, table descriptions, business terms, solved questions
  eval/              test questions and results
frontend/            React app
docs/                the documentation website
notebooks/           explore the databases and the knowledge graph
```

[A guide to every file](docs/03-codebase-guide.md).

## API overview

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/signup`, `/api/auth/login`, `/api/auth/password` | accounts; returns a login token |
| GET/PATCH | `/api/users`, `/api/users/{id}/role` | list users and set roles (admin) |
| GET | `/api/people` | employees and accounts together (admin) |
| POST/PATCH/DELETE | `/api/employees`, `/api/employees/{id}/role`, `/api/employees/{id}` | manage the employee list (admin) |
| GET | `/api/changes`, `/api/changes/{id}` | data change requests |
| PUT/POST | `/api/changes/{id}/sql`, `/approve`, `/reject`, `/cancel` | review a data change |
| GET/POST | `/api/sessions` | list or create chat sessions |
| GET/PATCH/DELETE | `/api/sessions/{id}` | open (with messages and results), rename, delete |
| GET | `/api/memory/search?q=` | search your own past questions and answers |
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
- [x] Few-shot worked examples from the knowledge graph, with a reviewed script to add 👍 answers
- [ ] End-to-end accuracy with a hosted model (Gemini / Groq free tier)
- [x] Human approval for data changes, with roles and an audit log
- [x] Authentication (passwords, signed tokens, viewer / editor / admin)
- [x] Clarifying questions
- [x] Search in past conversations by meaning, words and date

## License

[MIT](LICENSE)
