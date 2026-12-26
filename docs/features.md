# Features

Everything the platform does today, grouped by what it is for. Each item links to the page that explains it.

## Ask in plain English, get an answer

| Feature | What it means for the user |
|---|---|
| **Natural language → SQL** | Type "Which carriers have the worst on-time delivery rate?" and the SQL agent writes the query. No SQL knowledge needed. |
| **Self-correcting queries** | If the database rejects a query, the error goes back to the agent, which fixes it (up to 3 attempts). Empty or broken queries are rejected before they run. |
| **Automatic charts** | The chart agent picks bar, horizontal bar, line, area, pie, scatter, a single big number (KPI) or "table only", depending on the data's shape. A one-value answer becomes a stat tile, not a pointless chart. |
| **Plain-English explanations** | Summary, key findings, "why it matters · what to check next" and follow-up questions, built on [verified facts](08-explanations.md). |
| **Live streaming** | Progress steps appear as they happen; the SQL and table show as soon as the query runs, then the chart and explanation as each is ready. |
| **Suggested follow-ups** | Every answer ends with clickable next questions. |

## Trustworthy answers

| Feature | What it means |
|---|---|
| **Facts engine** | Highest, lowest, share of total, trend and outliers are computed in Python, not by the model. |
| **Number verification** | Every number in the explanation is checked against the data; one automatic retry; anything still unverified is flagged ⚠. Verified answers show ✓. |
| **Assumptions shown** | "This answer assumed: only rows where status is Overdue; 'Revenue' means …", read from the SQL itself. |
| **Glossary-aware** | 20 business terms (Revenue, OTIF, Stockout, Gross Margin, …) with exact definitions, so "revenue" means the same thing every time. |
| **Safe by design** | Only a single `SELECT` is allowed (parsed with `sqlglot`), only known tables, a read-only database user, a timeout and a row limit. A question can never change data. |
| **Data changes with human approval** | Editors can ask for a change in plain English. An admin sees the exact rows before and after, can edit the SQL, and approves it. Nothing is saved before that ([guide 9](09-accounts-and-approvals.md)). |
| **Asks instead of guessing** | If a message is too vague, or a change has no value, the app asks one short question. |
| **Login and roles** | Passwords (Argon2), signed tokens, and viewer / editor / admin roles. An admin lists employees with a role; they get it when they sign up. |
| **Relative dates follow the data** | "Last month" counts from the latest day in the data, so answers do not go empty as time passes. |

## Conversations

| Feature | What it means |
|---|---|
| **Chat history** | Reopen any earlier chat and keep asking. Results, charts and explanations are stored. |
| **Search past questions** | "What did we find about late carriers last week?" finds your old answers by meaning, with their dates. Open the report or run it again. Private to each person. |
| **Follow-up questions** | "Now only for 2025" or "split that by region" are rewritten into a full question using the earlier turns. |
| **Questions about an answer** | "Why is RapidRoute so low?", "explain this chart", "what does this SQL do?" are answered from the previous result without running a new query. |
| **Smart routing** | Greetings and off-topic questions get a short reply instead of a SQL attempt. |

## Graph RAG: only the schema each question needs

| Feature | What it means |
|---|---|
| **Metadata knowledge graph** | Tables, columns (with descriptions), glossary terms, example values and worked examples as nodes in Neo4j, linked by keys, joins and term definitions. [Details](07-graph-rag.md) |
| **Hybrid search** | Keyword (full-text) and meaning (vector embeddings) searches, fused. |
| **Table and column selection** | Picks the tables, adds the bridge tables needed to join them, and describes only the relevant columns in full. |
| **About 75–80% smaller prompts** | ~600 tokens of schema (worked examples included) instead of ~2,700, with every needed table found on all 48 test questions. |
| **Few-shot examples** | Similar questions answered correctly before are added to the prompt; thumbs-up answers can be added to that set. |
| **Safe fallback** | If the graph is unreachable, the full schema is used and the trace says so. |

## Feedback and observability

| Feature | What it means |
|---|---|
| **Feedback** | Helpful / Not right (👍 / 👎) with a category and a comment on every answer. |
| **Agent trace** | Under each answer: every step, the model used, tokens, time, retries, and what Graph RAG retrieved. |
| **Three levels of logging** | User (users, chats, messages, feedback), process (one row per question), model (one row per agent call) — all in Postgres. |
| **Analytics page** | Per user, per run and per agent/model: success rate, first-try SQL success, latency, tokens, thumbs-up rate. |
| **Evaluation scripts** | Retrieval quality (seconds, no LLM) and end-to-end SQL accuracy (full schema vs Graph RAG, any model) on 48 questions with hand-written correct SQL. |

## Works with any model and any database

| Feature | What it means |
|---|---|
| **Any LLM** | Ollama (local, free), Gemini, Claude, OpenAI, Groq, OpenRouter, or any OpenAI-compatible API, set in `.env`. A different model per agent is allowed. [Details](05-configuration-and-models.md) |
| **Any SQL database** | PostgreSQL, MySQL, SQLite, SQL Server, or any SQLAlchemy database; the SQL agent is told which dialect to write. |
| **Runs fully free and offline** | Local Postgres + Ollama + the free Neo4j Aura tier. No API keys required. |

## Engineering

| Feature | What it means |
|---|---|
| **LangGraph agents** | Router → schema context → SQL agent → validator → executor → chart and insight agents in parallel. |
| **Pydantic everywhere** | Settings, API models, agent outputs and graph state are typed and validated. |
| **Tests and CI** | 70+ backend tests (including the full agent pipeline on SQLite), lint, frontend build and Docker image builds on every push. |
| **Docker** | Separate backend and frontend images plus a Compose file. [Details](06-deployment.md) |
| **Documentation site** | This site, built with MkDocs and published with GitHub Pages. |
| **Notebooks** | Explore the Postgres data, and build the knowledge graph step by step. |

## Screens

The app is laid out as a set of reports, not a chat: one page per question.

**One question, one report.** The evidence is on the left, the explanation on the right.

![A report with chart and explanation](images/report.png)

**Progress as it happens.** Each stop on the line is one step of the agents. Results show up as soon as they are ready.

![Live progress](images/live.png)

**Start page.** Questions to try, by area.

![Start page](images/home.png)

**An old conversation, found again:**

![Past answers with their dates, and buttons to open or run them again](images/memory.png)

**Data change waiting for an admin.**

![Data change with approve, edit and reject](images/approve.png)

**Every step of an answer.**

![Steps with models, tokens and the tables Graph RAG picked](images/trace.png)

**People.** An admin adds employees and sets their role.

![Employee list with a role for each person](images/people.png)

**Usage.**

![Usage numbers per person, for everyone and per agent](images/usage.png)

**Log in.**

![Login page](images/login.png)

## Presenting it in two minutes

For an interview, a demo or a potential customer:

1. **The problem (15 s).** Managers have questions; the answers are in a database; only analysts can write SQL, so
   people wait days for a simple number.
2. **The demo (45 s).** Ask "Which carriers have the worst on-time delivery rate?". Point at the live steps, the SQL,
   the chart, and the explanation with **✓ numbers checked**. Then ask "why is RapidRoute so low?" and show it answers
   from the same result.
3. **What makes it different (45 s).**
    - *Graph RAG:* "Real company databases have hundreds of tables. Instead of sending the whole schema to the model,
      a knowledge graph picks the tables, joins and business terms each question needs: about 75–80% smaller prompts, and every
      needed table found on 48 test questions, including 14 held out from tuning."
    - *Trust:* "The model never does arithmetic. Numbers are computed in Python, every number it writes is verified,
      and the assumptions are shown. If it gets a number wrong, you see a warning instead of a confident mistake."
    - *Safety:* "Questions run as a read-only user, SELECT only, with timeouts. A data change needs a person: previewed, approved by a second user, and logged."
4. **Proof (15 s).** Open the agent trace and the analytics page: every step, model, token and rating is logged, and
   the evaluation scripts measure accuracy, so improvements are numbers, not opinions.

Likely questions and short answers:

| Question | Answer |
|---|---|
| "What if the SQL is wrong?" | The database error goes back to the agent (3 attempts); the user sees the SQL and the assumptions; 👎 feedback is logged and reviewed. |
| "Is our data sent anywhere?" | Not with local models (Ollama): everything runs on your own machine. With a hosted model only the schema and result rows are sent. |
| "Does it work with our database?" | Postgres, MySQL, SQL Server, SQLite and more; you add descriptions of your tables and a glossary of your terms. |
| "Why a graph and not just vector search?" | Vectors find similar *words*; the graph also knows how tables *join* and which columns a business term *uses*, so it can add the bridge tables a correct query needs. |
| "How do you know it's accurate?" | 48 questions with hand-written correct SQL; retrieval and end-to-end accuracy are measured by scripts, per model. |
