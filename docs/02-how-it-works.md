# 2. How it works

## The big picture

![How Sift answers a question, from the question to the checked answer](images/architecture.svg)

There are three running pieces: the **frontend** (what you see), the **backend** (the brain), and **Postgres**
(the data and the logs). The backend calls an **LLM** (large language model) for the steps that need language
understanding.

## What happens when you ask a question

Example: *"Which carriers have the worst on-time delivery rate?"*

```mermaid
flowchart TD
    Q(["Your message"]):::done --> R["<b>router</b><br/>what kind of message is this?"]:::llm
    R -- "small talk, off-topic<br/>or unclear" --> F
    R -- "about the last answer" --> P["<b>explain_previous</b><br/>answers from the saved result"]:::llm --> F
    R -- "about an earlier<br/>conversation" --> M["<b>recall_past</b><br/>searches your old answers"]:::code --> F
    R -- "question or data change" --> S["<b>load_schema_context</b><br/>tables, columns, business terms"]:::code
    S -- "question" --> A["<b>sql_agent</b><br/>writes one SELECT"]:::llm
    A --> V["<b>validate_sql</b><br/>safety check"]:::code
    V -- "ok" --> X["<b>execute_sql</b><br/>read-only"]:::code
    V -. "invalid: try again" .-> A
    X -. "database error: try again" .-> A
    X -- "rows" --> C["<b>chart_agent</b>"]:::llm --> F
    X -- "rows" --> I["<b>insight_agent</b><br/>numbers are checked"]:::llm --> F
    S -- "data change" --> W["<b>change_agent</b><br/>writes one edit"]:::llm
    W --> D["<b>preview_change</b><br/>run, then rolled back"]:::code
    D -. "error: try again" .-> W
    D -- "waits for an admin" --> F["<b>finalize</b><br/>save and send the answer"]:::done
    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#0f172a
    classDef code fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef human fill:#fef3c7,stroke:#d97706,color:#0f172a
    classDef store fill:#e0f2fe,stroke:#0284c7,color:#0f172a
    classDef done fill:#dcfce7,stroke:#16a34a,color:#0f172a
```

Purple steps call an LLM. Grey steps are plain code. Dotted arrows are retries, at most 3 attempts in total.
If every attempt fails, or the LLM can't be reached, the graph goes straight to `finalize` with a clear error message.

| Step | What it does | Uses the LLM? |
|---|---|---|
| **router** | Decides what the message is: a data question, a data change, a question about the last answer, small talk ("hi"), off-topic, or too vague. For follow-ups, rewrites the question so it makes sense alone: "now by region" becomes "On-time delivery rate by carrier and region". | yes |
| **load_schema_context** | Builds the "cheat sheet" for the SQL agent: every table, column, join key and glossary term. With `SCHEMA_CONTEXT_MODE=graph_rag`, only the tables and columns this question needs, retrieved from a knowledge graph (see [Graph RAG](07-graph-rag.md)). | no |
| **sql_agent** | Writes one SQL `SELECT` query. On a retry it also sees its previous attempts and the exact error messages. | yes |
| **validate_sql** | Safety check before anything touches the database (see below). | no |
| **execute_sql** | Runs the query read-only, with a 15-second timeout and at most 1,000 rows. | no |
| **chart_agent** | Picks the best chart type and which columns go on which axis. | sometimes |
| **insight_agent** | Writes the summary, key findings, recommendations and 3 follow-up questions. | sometimes |
| **explain_previous** | Answers "explain this chart" or "why is X low?" from the saved result, without a new query. | yes |
| **change_agent**, **preview_change** | For data changes: write one edit, then try it and roll it back to show the rows. A person approves it later ([guide 9](09-accounts-and-approvals.md)). | change_agent only |
| **finalize** | Decides the final status (success / failed / answered / waiting for approval) and the answer text. | no |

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

This short memory is per chat: a new chat starts fresh. Reopening an old chat from the sidebar restores its memory, because it
is rebuilt from the database. Small local models (3B) sometimes misunderstand follow-ups; hosted models handle them much better.

## Finding old conversations (long-term memory)

Ask "what did we find about late carriers last week?" in any chat, or type in **Search past questions** on the left.
You get the old answers with their dates, a button to open the full report and, where possible, one to run the question
again.

1. **Noticing it.** Plain code in the router recognises questions about earlier conversations. "What did we *sell* last
   week?" is still a normal data question.
2. **Time words.** "yesterday", "last week", "5 days ago" become real dates. If nothing fits those dates, the app says
   so and shows matches from other days.
3. **Searching.** Every saved answer is compared with the topic in two ways: by meaning (embeddings, so "late shipping
   companies" finds "worst on-time delivery rate") and by shared words. Without an embedding model, only words are used.
4. **Answering.** No chat model writes the reply. The app shows saved answers, so it cannot make up a memory. If nothing
   is close enough, it says that it found nothing.

Rules: people only find their **own** questions (admins too), deleting a chat removes it from this memory, and only
answers that worked are searched. New answers are indexed in the table `run_memories` the first time someone searches.
The cutoff is `MEMORY_MIN_SCORE`; it was set with a small check on `nomic-embed-text`, so test it again if you change the
embedding model.

The app does not remember facts about a person yet, such as "I only look after the West region".

## What gets stored: three levels of logs

Everything goes into the `analytics_app` database, schema `app`:

| Level | Table | One row per… | Main columns |
|---|---|---|---|
| **User** | `users` | person (logs in with a username) | username, display_name, role, created_at, last_seen_at |
| | `employees` | person an admin has listed | name, username, role given at sign-up |
| | `chat_sessions` | conversation | user_id, title, updated_at, is_deleted (deleting a chat hides it but keeps its logs) |
| | `messages` | chat message | role (user / assistant), content, run_id |
| | `feedback` | rating on an answer | rating (+1 / −1), category (wrong_sql, wrong_chart, …), comment |
| **Process** | `query_runs` | question that went through the agents | status, final_sql, sql_attempts, row_count, latency_ms, prompt/completion tokens, result preview, chart_spec, insights |
| **Model** | `agent_steps` | single agent step (≈ one LLM call) | node, agent, model (`provider:model`), status, attempt, input prompt, output, error, tokens, latency_ms |

These logs make it possible to:
- **reopen old chats**, with charts and tables, because results are stored on `query_runs`
- open the **agent trace** (**See every step** on each answer): every step, prompt, output, tokens and timing
- use the **analytics page**: success rate, first-try SQL success, latency, tokens and thumbs-up rate, plus per-agent and per-model stats
- **compare models**: run the same questions on Ollama and on Gemini, then compare by `model` in `agent_steps`
- **find what to fix**: thumbs-down answers show which questions fail; 👍 answers can become worked examples after a review ([how](07-graph-rag.md#the-learning-loop))

## Graph RAG

The SQL agent can receive either the **whole** schema and glossary (`SCHEMA_CONTEXT_MODE=full`, about 2,700 tokens)
or only the part the question needs (`SCHEMA_CONTEXT_MODE=graph_rag`, about 500 tokens).

Graph RAG stores tables, columns, glossary terms and example values as a **knowledge graph** in Neo4j. For each
question it finds the closest nodes (keyword + vector search), follows the graph to the tables and columns they
belong to, adds the join path between the tables, and sends the SQL agent only that. Only `load_schema_context` changes; the agents
are the same. Full details and evaluation results: [Graph RAG](07-graph-rag.md).
