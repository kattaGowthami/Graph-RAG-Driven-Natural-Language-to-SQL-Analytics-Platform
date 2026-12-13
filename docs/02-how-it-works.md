# 2. How it works

## The big picture

```
 Browser (React, :3000)                 Backend (FastAPI, :8000)                    PostgreSQL (:5432)
 ┌─────────────────────┐   HTTP + SSE   ┌──────────────────────────────┐            ┌──────────────────────┐
 │ chat, chart, table, │ ─────────────► │ API routes                   │            │ supply_chain  (data) │
 │ feedback, analytics │ ◄───────────── │   └─ chat service            │ read-only  │ analytics_app (logs) │
 └─────────────────────┘  live updates  │        └─ LangGraph agents ──┼──────────► └──────────────────────┘
                                        │             │                │
                                        └─────────────┼────────────────┘
                                                      ▼
                                       LLM provider (Ollama locally, or Gemini /
                                       OpenAI / Claude / Groq / OpenRouter)
```

There are three running pieces: the **frontend** (what you see), the **backend** (the brain), and **Postgres**
(the data and the logs). The backend calls an **LLM** (large language model) for the steps that need language
understanding.

## What happens when you ask a question

Example: *"Which carriers have the worst on-time delivery rate?"*

```
START
  │
  ▼
① router ──── greeting / off-topic? ── reply directly ────────────────────────┐
  │ data question                                                              │
  ▼                                                                            │
② load_schema_context     (which tables/columns exist + business glossary)     │
  │                                                                            │
  ▼                                                                            │
③ sql_agent  ◄────────────── fix and retry (max 3 attempts) ──────┐            │
  │                                                               │            │
  ▼                                                               │            │
④ validate_sql ── unsafe or invalid? ─────────────────────────────┤            │
  │ ok                                                            │            │
  ▼                                                               │            │
⑤ execute_sql ── database error? ─────────────────────────────────┘            │
  │ rows                                                                       │
  ├────────────────┐   (run at the same time)                                  │
  ▼                ▼                                                           │
⑥ chart_agent   ⑦ insight_agent                                                │
  └───────┬────────┘                                                           │
          ▼                                                                    │
⑧ finalize ◄───────────────────────────────────────────────────────────────────┘
  │
 END   → answer saved to the database and sent to the browser
```

| Step | What it does | Uses the LLM? |
|---|---|---|
| ① **router** | Decides whether this is a data question, small talk ("hi") or off-topic. For follow-ups, rewrites the question so it makes sense alone: "now by region" becomes "On-time delivery rate by carrier and region". | yes |
| ② **load_schema_context** | Builds the "cheat sheet" for the SQL agent: every table, column, join key and glossary term. *(Phase 2 replaces this one step with Graph RAG.)* | no |
| ③ **sql_agent** | Writes one SQL `SELECT` query. On a retry it also sees its previous attempts and the exact error messages. | yes |
| ④ **validate_sql** | Safety check before anything touches the database (see below). | no |
| ⑤ **execute_sql** | Runs the query read-only, with a 15-second timeout and at most 1,000 rows. | no |
| ⑥ **chart_agent** | Picks the best chart type and which columns go on which axis. | sometimes |
| ⑦ **insight_agent** | Writes the summary, key findings, recommendations and 3 follow-up questions. | sometimes |
| ⑧ **finalize** | Decides the final status (success / failed / answered) and the answer text. | no |

The steps and their connections are defined in `backend/app/graph/builder.py`. Each step's code is in `backend/app/graph/nodes.py`.

### Why use agents instead of one big prompt?

Each agent has one small job and a strict output format (a Pydantic model), so its output can be checked.
Ordinary code connects them: validation, retries and running steps in parallel are reliable code, not LLM guesswork.

## The self-correcting SQL loop

LLMs sometimes write SQL with a wrong column name or a syntax error. Instead of failing, the error is sent back:

```
attempt 1:  SELECT ontime FROM shipments          → DB error: column "ontime" does not exist
attempt 2:  (sees attempt 1 + the error) SELECT carrier, AVG(...) ... → works
```
After 3 failed attempts (`MAX_SQL_ATTEMPTS`), the user gets a clear failure message. The agent trace shows every attempt.

## Safety: why the agent can't damage the database

There are two independent layers, so even if one fails the data is safe.

1. **Static check before running** (`backend/app/services/sql_validator.py`, using the `sqlglot` SQL parser):
   - exactly one statement, and it must be a `SELECT`
   - no `INSERT`, `UPDATE`, `DELETE`, `DROP`, `CREATE`, `ALTER`, `TRUNCATE`, `COPY`, `GRANT`, `SELECT INTO`
   - only known tables (so no system tables such as `pg_user`, and no app tables such as `app.users`)
   - no dangerous functions (`pg_sleep`, `pg_read_file`, `dblink`, …)
   - adds a `LIMIT` if there isn't one
2. **Database permissions**: queries run as `sc_reader`, a user that can only read, inside a `READ ONLY`
   transaction with a timeout. We tested this: a `DELETE` sent straight to the database, skipping the validator, is rejected.

## Streaming: results appear as they're ready

The browser calls `POST /api/chat/stream`, and the backend replies with **Server-Sent Events (SSE)**: a connection
that stays open and sends small JSON messages as things happen.

```
data: {"type":"session",  ...}                                   ← chat + run created
data: {"type":"progress", "node":"router", ...}                  ← "Understanding the question ✓"
data: {"type":"progress", "node":"sql_agent", "data":{"sql":…}}  ← "Writing SQL ✓"
data: {"type":"progress", "node":"execute_sql", "data":{"sql":…, "columns":…, "rows":…}}   ← table + SQL appear
data: {"type":"progress", "node":"chart_agent", "data":{"chart":…}}       ← chart appears
data: {"type":"progress", "node":"insight_agent", "data":{"insights":…}}  ← summary appears
data: {"type":"final",    "data":{"assistant_message":…}}         ← saved answer with feedback buttons
```

The SQL and the table show up **as soon as the query has run**. The chart and the summary then appear as each agent
finishes; the two run in parallel, so either may come first. Backend: `backend/app/services/chat_service.py`
(`_sse_progress`). Frontend: `frontend/src/api.ts` (`streamChat`) and `frontend/src/components/ChatView.tsx`.

`POST /api/chat` does the same work without streaming and returns everything at the end. It's useful for scripts and tests.

## Charts: the agent picks a chart *type*, not chart *code*

The chart agent returns a small description of the chart, never code:

```json
{ "chart_type": "bar", "title": "On-time rate by carrier", "x_field": "carrier", "y_fields": ["on_time_pct"],
  "series_field": null }
```
The frontend (`frontend/src/components/ChartView.tsx`) draws it with the Recharts library. Why not let the LLM write
chart code?
- **Safe**: running code an LLM wrote in someone's browser is risky; a description can only draw a chart.
- **Reliable**: the backend checks the columns exist and are numeric. If the LLM picks wrong ones, a rule-based fallback picks for it.
- **Consistent**: every chart has the same colours, fonts, tooltips and number formatting.

Chart types: `bar`, `horizontal_bar` (long or many category names), `line` and `area` (trends over time),
`pie` (shares of a whole, ≤ 7 slices), `scatter` (two numbers), `kpi` (one big number), `table` (no chart).

### Empty results and single numbers: no chart needed

| Result | Chart | Insight | LLM calls saved |
|---|---|---|---|
| **0 rows** | none; the table tab shows the empty result | instant fixed message ("returned no rows…") | chart + insight |
| **1 row with 1–2 columns** (e.g. "total revenue") | `kpi`: one big number | LLM explains it | chart |
| **No numeric column** (e.g. a list of supplier names) | `table` | LLM explains it | chart |
| Anything else | LLM chooses | LLM explains it | none |

These shortcuts make answers faster, which matters on a CPU-only machine where each LLM call takes seconds.

## Follow-up questions (conversation memory)

Each chat remembers its last 3 successful questions (`HISTORY_TURNS`), along with the SQL and a short answer for each:

1. The **router** rewrites the follow-up into a standalone question ("only for 2025" → "On-time delivery rate by
   carrier for 2025").
2. The **SQL agent** also sees the earlier questions and their SQL, so it can change the previous query instead of starting over.

Memory is per chat: a new chat starts fresh. Reopening an old chat from the sidebar restores its memory, because it
is rebuilt from the database. Small local models (3B) sometimes misunderstand follow-ups; hosted models handle them much better.

## What gets stored: three levels of logs

Everything goes into the `analytics_app` database, schema `app`:

| Level | Table | One row per… | Main columns |
|---|---|---|---|
| **User** | `users` | person (log in by username) | username, created_at, last_seen_at |
| | `chat_sessions` | conversation | user_id, title, updated_at, is_deleted (deleting a chat hides it but keeps its logs) |
| | `messages` | chat message | role (user / assistant), content, run_id |
| | `feedback` | rating on an answer | rating (+1 / −1), category (wrong_sql, wrong_chart, …), comment |
| **Process** | `query_runs` | question that went through the agents | status, final_sql, sql_attempts, row_count, latency_ms, prompt/completion tokens, result preview, chart_spec, insights |
| **Model** | `agent_steps` | single agent step (≈ one LLM call) | node, agent, model (`provider:model`), status, attempt, input prompt, output, error, tokens, latency_ms |

These logs make it possible to:
- **reopen old chats**, with charts and tables, because results are stored on `query_runs`
- open the **agent trace** (link under each answer): every step, prompt, output, tokens and timing
- use the **analytics page**: success rate, first-try SQL success, latency, tokens and thumbs-up rate, plus per-agent and per-model stats
- **compare models**: run the same questions on Ollama and on Gemini, then compare by `model` in `agent_steps`
- **build an evaluation set** from questions that got a thumbs-down

## Graph RAG (phase 2, coming next)

Right now the SQL agent receives the **whole** schema and glossary in every prompt (about 2,500 tokens). That works
for 8 tables, but a real company might have 500 tables, which won't fit in a prompt and would confuse the model.

Graph RAG will build a **knowledge graph** in which tables, columns and glossary terms are nodes, and "belongs to",
"joins with" and "means" are edges. For each question it will:
1. find the closest nodes using embeddings (vector search, with pgvector)
2. walk the graph to pull in related columns and the join path between the tables
3. send the SQL agent only that small, relevant part of the schema

Only step ② (`load_schema_context`) changes. The `SchemaContextProvider` interface in
`backend/app/services/metadata.py` is already in place for it. The full-schema results gathered now are the
**baseline**: Graph RAG has to match them on accuracy while using far fewer tokens.
