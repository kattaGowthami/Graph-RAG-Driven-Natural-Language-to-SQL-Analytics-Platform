# 5. Configuration and models

All settings live in **`backend/.env`**. The template, with comments, is `backend/.env.example`. The code that reads
them is `backend/app/config.py`.

Rules:
- **Restart the backend after any `.env` change**: `Ctrl+C`, then `uv run uvicorn app.main:app --reload --port 8000`.
- `KEY=` (empty) means "not set".
- **Never commit `.env`** or paste keys into code, chat messages or notebooks. `.env` is already git-ignored.
- After changing models, check http://localhost:8000/api/health (or hover over the Model dot in the top bar). It shows
  each agent's `provider:model` and any problem, such as a missing key or a model that isn't downloaded.

## How model selection works

There are 4 agents: **router**, **sql**, **chart** and **insight**. For each one, the backend picks:
- **provider**: `<AGENT>_PROVIDER` if set, otherwise `LLM_PROVIDER`
- **model**: `<AGENT>_MODEL`, named the way that provider names its models

So you can use one provider for everything, or mix them, for example a strong model for SQL and a cheap one for the rest.

> Model names change often. The names below were current when this was written. If a provider says "model not
> found", check its model list (links at the end) and update the `*_MODEL` lines.

---

## Recipes: copy, paste, add your key

Only the lines shown need to change. Leave everything else as it is.

### Ollama (local, free; the current setup)
```ini
LLM_PROVIDER=ollama
ROUTER_MODEL=qwen2.5:3b
SQL_MODEL=qwen2.5:3b
CHART_MODEL=qwen2.5:3b
INSIGHT_MODEL=qwen2.5:3b
```
Every model must be downloaded first (`ollama pull <model>`). On 8 GB of RAM, use the same model for all four agents.
With 16 GB or more, `SQL_MODEL=qwen2.5-coder:7b` writes better SQL.

### Which free local model?

No API key is needed for any of these; download with `ollama pull <name>`. Load only **one** at a time on 8 GB of
RAM (two models at once ran WSL out of memory during testing).

| Model | Download | Good for | Notes |
|---|---|---|---|
| `qwen2.5:3b` | 1.9 GB | everything on 8 GB, the current setup | fastest; SQL is right about half the time on hard questions |
| `qwen2.5-coder:7b` | 4.7 GB | the SQL agent | trained on code, writes better SQL; about 2× slower on CPU |
| `qwen3.5:4b` | 3.3 GB | all agents | newer generation; a "thinking" model, so keep `OLLAMA_THINK=auto` (thinking off) for speed |
| `qwen3:4b`, `phi4-mini`, `gemma3:4b` | 2.5–3.4 GB | alternatives to try | same size class |

Measured with `scripts/evaluate_sql_accuracy.py` on the 14 held-out questions (SQL agent only, CPU only):

| SQL model | Full schema | Graph RAG | SQL prompt tokens (full → Graph RAG) |
|---|---|---|---|
| `qwen2.5:3b` | 7/14 | 6/14 | 2,815 → 894 |

Run it for any model yourself (each takes 15–40 minutes on a laptop CPU):

```bash
cd backend
ollama pull qwen2.5-coder:7b
uv run python scripts/evaluate_sql_accuracy.py --set holdout --model qwen2.5-coder:7b
# report: eval/results/e2e_holdout_ollama_qwen2.5-coder_7b_latest.md
```

With 14 questions, one question is 7 percentage points, so small differences are noise. The bigger step up is a
hosted model: Gemini and Groq both have free tiers (a key is free to create) and write noticeably better SQL than any
model that fits in 8 GB.

### Google Gemini
Get a key at https://aistudio.google.com → **Get API key** (free tier available).
```ini
LLM_PROVIDER=gemini
GEMINI_API_KEY=paste-your-key-here
ROUTER_MODEL=gemini-2.5-flash
SQL_MODEL=gemini-2.5-flash
CHART_MODEL=gemini-2.5-flash
INSIGHT_MODEL=gemini-2.5-flash
```
`SQL_MODEL=gemini-2.5-pro` is stronger but slower and has tighter free limits.

### Anthropic Claude
Get a key at https://console.anthropic.com → **API Keys** (paid; needs credit).
```ini
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=paste-your-key-here
ROUTER_MODEL=claude-haiku-5-5
SQL_MODEL=claude-sonnet-5-5
CHART_MODEL=claude-haiku-5-5
INSIGHT_MODEL=claude-sonnet-5-5
```
Haiku is fast and cheap for the simple agents; Sonnet is strong at SQL and analysis. `claude-opus-5-5` is the most capable.

### OpenAI
Get a key at https://platform.openai.com → **API keys** (paid; needs credit).
```ini
LLM_PROVIDER=openai
OPENAI_API_KEY=paste-your-key-here
ROUTER_MODEL=gpt-4.1-mini
SQL_MODEL=gpt-4.1
CHART_MODEL=gpt-4.1-mini
INSIGHT_MODEL=gpt-4.1-mini
```
`OPENAI_BASE_URL` is only for proxies or Azure-style endpoints; leave it empty otherwise.

### Groq (free tier, very fast open models)
Get a key at https://console.groq.com → **API Keys**.
```ini
LLM_PROVIDER=groq
GROQ_API_KEY=paste-your-key-here
ROUTER_MODEL=llama-3.3-70b-versatile
SQL_MODEL=llama-3.3-70b-versatile
CHART_MODEL=llama-3.3-70b-versatile
INSIGHT_MODEL=llama-3.3-70b-versatile
```

### OpenRouter (one key, hundreds of models, some free)
Get a key at https://openrouter.ai/keys. Model names look like `company/model`; names ending in `:free` cost nothing.
```ini
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=paste-your-key-here
ROUTER_MODEL=google/gemini-2.5-flash
SQL_MODEL=anthropic/claude-sonnet-5-5
CHART_MODEL=google/gemini-2.5-flash
INSIGHT_MODEL=google/gemini-2.5-flash
```

### Any other OpenAI-compatible API (GitHub Models, Together, DeepSeek, LM Studio, vLLM…)
```ini
LLM_PROVIDER=openai_compatible
OPENAI_COMPATIBLE_BASE_URL=https://models.github.ai/inference    # the provider's OpenAI-style URL
OPENAI_COMPATIBLE_API_KEY=paste-your-key-here                   # e.g. a GitHub token for GitHub Models
ROUTER_MODEL=openai/gpt-4.1-mini
SQL_MODEL=openai/gpt-4.1-mini
CHART_MODEL=openai/gpt-4.1-mini
INSIGHT_MODEL=openai/gpt-4.1-mini
```

### Mix providers (one per agent)
The default provider covers everything; the per-agent lines override it:
```ini
LLM_PROVIDER=ollama               # router + chart stay local and free
ROUTER_MODEL=qwen2.5:3b
CHART_MODEL=qwen2.5:3b

SQL_PROVIDER=gemini               # the hard part goes to a strong hosted model
SQL_MODEL=gemini-2.5-flash
GEMINI_API_KEY=paste-your-key-here

INSIGHT_PROVIDER=groq
INSIGHT_MODEL=llama-3.3-70b-versatile
GROQ_API_KEY=paste-your-key-here
```
Every agent step is logged with its `provider:model`, so the **Analytics** page lets you compare models on
latency, tokens and error rate. Thumbs-up/down feedback is stored per answer, too.

### If a provider returns badly formatted answers
Models get structured (JSON) output in one of three ways. `auto` picks the best one for each provider. If you see
errors like "output did not match …", try forcing another:
```ini
LLM_STRUCTURED_METHOD=function_calling    # or json_schema, json_mode; default auto
```

---

## Every setting

### Databases

| Setting | Default | Meaning |
|---|---|---|
| `APP_DATABASE_URL` | `postgresql+psycopg://app_user:app_pass@localhost:5432/analytics_app` | where users, chats, logs and feedback are stored (must be Postgres) |
| `DOMAIN_ADMIN_URL` | `…sc_admin:sc_admin_pass@…/supply_chain` | used only by `load_domain_data.py` |
| `DOMAIN_READONLY_URL` | `…sc_reader:sc_reader_pass@…/supply_chain` | where generated SQL runs. **Any SQLAlchemy URL** (see below) |
| `DOMAIN_SCHEMA` | `supply_chain` | schema holding the tables; empty for SQLite |
| `DOMAIN_DIALECT` | *(empty = from the URL)* | force a SQL dialect: `postgres`, `mysql`, `sqlite`, `tsql`, `snowflake`, `bigquery`, … |

A URL's format is `driver://user:password@host:port/database`. The `+psycopg` part names the Python driver; other
tools (psql, DBeaver) use the plain `postgresql://…` form.

### LLM

| Setting | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | default provider: `ollama`, `openai`, `gemini`, `anthropic`, `groq`, `openrouter`, `openai_compatible` |
| `ROUTER_PROVIDER` / `SQL_PROVIDER` / `CHART_PROVIDER` / `INSIGHT_PROVIDER` | *(empty)* | per-agent override |
| `ROUTER_MODEL` / `SQL_MODEL` / `CHART_MODEL` / `INSIGHT_MODEL` | Ollama qwen models | model per agent |
| `LLM_TEMPERATURE` | `0` | 0 = most predictable answers (best for SQL) |
| `LLM_TIMEOUT_S` | `180` | seconds before an LLM call is abandoned |
| `LLM_MAX_RETRIES` | `2` | automatic retries on network errors (hosted providers) |
| `LLM_MAX_TOKENS` | `4096` | maximum answer length (OpenAI, Anthropic) |
| `LLM_STRUCTURED_METHOD` | `auto` | see above |
| `LLM_NUM_CTX` | `8192` | Ollama context window; lower it (e.g. 4096) to save memory |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | where Ollama runs |
| `OLLAMA_THINK` | `auto` | thinking (reasoning) models: `auto` turns thinking off for qwen3/qwen3.5, deepseek-r1 and similar (much faster, SQL is just as good); `on` / `off` force it |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL` | | OpenAI |
| `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | | Google Gemini |
| `ANTHROPIC_API_KEY` | | Anthropic Claude |
| `GROQ_API_KEY` | | Groq |
| `OPENROUTER_API_KEY` | | OpenRouter |
| `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_API_KEY` | | any OpenAI-compatible server |

### Agent behaviour

| Setting | Default | Meaning |
|---|---|---|
| `SCHEMA_CONTEXT_MODE` | `full` | `full` = whole schema in the prompt; `graph_rag` = only the retrieved tables/columns. Graph RAG settings (`NEO4J_*`, `EMBEDDING_*`, `GRAPH_RAG_*`): see [Graph RAG](07-graph-rag.md#settings) |
| `MAX_SQL_ATTEMPTS` | `3` | how many times the SQL agent may fix its own query |
| `QUERY_TIMEOUT_MS` | `15000` | maximum time a generated query may run |
| `MAX_RESULT_ROWS` | `1000` | rows returned at most (the UI saves the first 500 with the chat) |
| `HISTORY_TURNS` | `3` | earlier questions remembered for follow-ups |
| `MEMORY_MIN_SCORE` | `0.56` | how close in meaning an old answer must be to be found; tuned for `nomic-embed-text` |

---

## Using a different database for the data

The app is not tied to supply chains: that is only the sample data. To use your own database:

1. Change `DOMAIN_READONLY_URL` (and `DOMAIN_SCHEMA`) in `backend/.env`, and install the driver (table below).
2. Describe your data in `backend/metadata/`:

    | File | What to write |
    |---|---|
    | `dataset.yaml` | what the data is about, extra SQL rules, and the questions shown on the start page |
    | `tables.yaml` | your tables, columns and how they join |
    | `glossary.yaml` | your business terms, such as "revenue" or "active patient" |
    | `examples.yaml` | solved questions with correct SQL. Replace the sample ones, or empty the list |

3. With Graph RAG on, rebuild the graph: `uv run python scripts/build_knowledge_graph.py`.
4. Restart the backend.

| Database | `DOMAIN_READONLY_URL` example | Install the driver |
|---|---|---|
| PostgreSQL | `postgresql+psycopg://user:pass@host:5432/db` | included |
| MySQL / MariaDB | `mysql+pymysql://user:pass@host:3306/db` | `uv add pymysql` |
| SQLite | `sqlite:////home/me/data/shop.db` (4 slashes = absolute path) | included |
| SQL Server | `mssql+pyodbc://user:pass@my_dsn` | `uv add pyodbc` (+ the ODBC driver) |
| Snowflake, BigQuery, DuckDB, … | that dialect's SQLAlchemy URL | its SQLAlchemy package; set `DOMAIN_DIALECT` |

Each database client runs queries read-only in its own way (see the codebase guide). Always connect with a
**read-only database user** as a second layer of protection.

---

## Adding a new provider or database (for developers)

**New LLM provider:** in `backend/app/llm/providers.py`, subclass `LangChainClient`. Set `provider = "name"`,
implement `build_chat_model(model)` and `check()`, then add the class to `PROVIDERS` in `factory.py` (or decorate
it with `@register_provider`). Add its key setting to `config.py` and `.env.example`, and its name to `ProviderName`.

**New database type:** subclass `SQLAlchemyDataSource` in `backend/app/datasources/sqlalchemy_source.py`, set
`dialect` and `display_name`, implement `prepare(conn)` with that database's read-only and timeout commands, and
register it in `DATASOURCES` in `factory.py`. Add SQL hints for the dialect to `DIALECT_HINTS` in `graph/prompts.py`.

## Where to find current model names

- Gemini: https://ai.google.dev/gemini-api/docs/models
- Anthropic: https://docs.anthropic.com/en/docs/about-claude/models
- OpenAI: https://platform.openai.com/docs/models
- Groq: https://console.groq.com/docs/models
- OpenRouter: https://openrouter.ai/models
- Ollama: https://ollama.com/library
