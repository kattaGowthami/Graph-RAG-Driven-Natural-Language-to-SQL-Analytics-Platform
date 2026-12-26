# 7. Graph RAG: picking the right tables for each question

## The problem it solves

To write SQL, the SQL agent needs to know the tables, columns, join keys and business terms. In the baseline
(`SCHEMA_CONTEXT_MODE=full`) the agent gets **everything** in every prompt: about **2,700 tokens** for our 8 tables.

That works here, but a real company database may have hundreds of tables. Sending all of them is slow and
expensive, may not fit in the prompt at all, and confuses the model: the more irrelevant tables it sees, the more
likely it picks a wrong one.

**Graph RAG** sends only what the question needs. For "Which carriers have the worst on-time delivery rate?" the agent
gets one table (`shipments`) and the "On-Time Delivery Rate" definition, about **450 tokens**.

- **RAG** (retrieval-augmented generation): before the model writes anything, *retrieve* the relevant knowledge and
  put only that in the prompt.
- **Graph**: the knowledge is stored as a graph, so related things can be found by following connections, e.g. how
  to join `products` to `customers`.

## The knowledge graph

The metadata files (`backend/metadata/tables.yaml` and `glossary.yaml`) are turned into a graph stored in
**Neo4j** (a graph database; we use the free Neo4j Aura cloud instance).

```mermaid
flowchart LR
    T1(["Term<br/><b>Revenue</b>"]):::llm
    T2(["Term<br/><b>Overdue Invoice</b>"]):::llm
    I["Table<br/><b>invoices</b>"]:::store
    U["Table<br/><b>customers</b>"]:::store
    C1("Column<br/><b>subtotal</b>"):::code
    C2("Column<br/><b>status</b>"):::code
    C3("Column<br/><b>customer_id</b>"):::code
    C4("Column<br/><b>customer_id</b>"):::code
    V[/"Value<br/><b>Overdue</b>"/]:::human
    E[["Example<br/><b>question + SQL</b>"]]:::done
    T1 -- USES_COLUMN --> C1
    T1 -- DEFINED_ON --> I
    T2 -- USES_COLUMN --> C2
    I -- HAS_COLUMN --> C1
    I -- HAS_COLUMN --> C2
    I -- HAS_COLUMN --> C3
    C2 -- HAS_VALUE --> V
    C3 -- REFERENCES --> C4
    U -- HAS_COLUMN --> C4
    I == "JOINS on customer_id" ==> U
    E -- USES_TABLE --> I
    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#0f172a
    classDef code fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef human fill:#fef3c7,stroke:#d97706,color:#0f172a
    classDef store fill:#e0f2fe,stroke:#0284c7,color:#0f172a
    classDef done fill:#dcfce7,stroke:#16a34a,color:#0f172a
```

This is a small piece of the graph. Purple = business terms, blue = tables, grey = columns, yellow = example values,
green = solved questions.

| Node | One per | Example key | Properties |
|---|---|---|---|
| `Table` | table (8) | `invoices` | name, description, primary_key |
| `Column` | column (84) | `invoices.status` | name, table, type, description, examples, is_pk, fk |
| `Term` | glossary term (20) | `term:Revenue` | name, synonyms, definition, sql_hint, tables |
| `Value` | example value of a text column (58) | `invoices.status=Overdue` | value, column |
| `Example` | worked example: a question with its correct SQL (34) | `example:0` | question, sql |

Every node also stores `search_text` (for keyword search), `embed_text` and `embedding` (a list of 768 numbers that
captures the meaning of the text, for semantic search).

| Relationship | Meaning |
|---|---|
| `HAS_COLUMN` | Table → its columns |
| `REFERENCES` | Column → the column it points to (foreign key) |
| `JOINS {on}` | Table → table it can be joined to, with the join condition |
| `HAS_VALUE` | Column → typical values ("Overdue", "Electronics", "RapidRoute") |
| `DEFINED_ON` | Term → tables it is computed from |
| `USES_COLUMN` | Term → columns its SQL hint uses |
| `USES_TABLE` | Example → tables its SQL uses |

`Example` nodes have their own vector index and are kept out of the schema search, so a worked example never
causes a table to be picked; it only shows the agent *how* a similar question was answered.

The notebook [`notebooks/knowledge_graph.ipynb`](https://github.com/kattaGowthami/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/blob/main/notebooks/knowledge_graph.ipynb)
builds the graph step by step with the actual Cypher (Neo4j's query language), shows every property, and runs
example graph queries.

## What happens for each question

Graph RAG replaces only the `load_schema_context` step of the pipeline; the agents don't change.

```mermaid
flowchart TD
    Q(["Which carriers have the worst<br/>on-time delivery rate?"]):::done
    Q --> K["<b>Keyword search</b><br/>exact words"]:::code
    Q --> V["<b>Vector search</b><br/>similar meaning"]:::code
    K --> H["<b>Combined hits</b>"]:::code
    V --> H
    H --> G["<b>Follow the graph</b><br/>value → column → table<br/>term → its columns and tables"]:::store
    G --> T["<b>Pick the tables</b>"]:::store
    T --> J["<b>Complete the joins</b><br/>shortest path, adds bridge tables"]:::store
    J --> C["<b>Pick the columns</b><br/>the rest are listed by name only"]:::store
    V --> E["<b>Similar solved questions</b><br/>at most 2"]:::human
    C --> P["<b>Short schema text</b>"]:::code
    E --> P
    P --> A["<b>SQL agent</b>"]:::llm
    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#0f172a
    classDef code fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef human fill:#fef3c7,stroke:#d97706,color:#0f172a
    classDef store fill:#e0f2fe,stroke:#0284c7,color:#0f172a
    classDef done fill:#dcfce7,stroke:#16a34a,color:#0f172a
```

1. **Search.** Two searches over all nodes:
    - *keyword* (Neo4j full-text index, English analyzer, so "carriers" matches "carrier")
    - *semantic* (vector index): the question is embedded with the same model and compared with every node's
      embedding, so "late deliveries" finds the "Late Shipment" term without the exact words.

    The two scores are combined. A node found by both ranks highest.
2. **Expand through the graph.** Every hit points to a table, often to a column: a `Column` to its table, a `Value`
   to its column and table, a `Term` to the columns it uses.
3. **Pick the tables.**
    - Tables named in the question are always kept ("per **warehouse**" → `warehouses`).
    - Glossary terms named in the question count as perfect matches ("revenue", "OTD", "DSO"). If none of a term's
      tables is selected yet, the tables its definition uses are added.
    - The remaining tables are ranked by the evidence pointing at them; those close enough to the best one are kept
      (`GRAPH_RAG_TABLE_THRESHOLD`, at most `GRAPH_RAG_MAX_TABLES`).
4. **Complete the joins.** Neo4j finds the shortest join path between the chosen tables and adds any table needed in
   between. Example: products → customers needs `invoice_lines` and `invoices`.
5. **Pick the columns.** Described in full: keys, join columns, `*_name` columns, date columns (for time questions),
   the columns the search pointed at, and the most similar others. The remaining columns of those tables are listed
   by **name only** ("other columns: …"), so the agent can still use them.
6. **Write the context.** Only the selected tables, the join keys between them and the relevant glossary terms.
7. **Follow-ups.** For "now split it by region", the tables used by the previous answer get a boost, so it stays
   on the same data.
8. **Worked examples (few-shot).** The closest `Example` nodes by meaning (at most `GRAPH_RAG_EXAMPLES_K`, only if
   similarity ≥ `GRAPH_RAG_EXAMPLE_MIN_SCORE`) are added as "similar questions answered correctly before", with
   their SQL. Small models copy patterns well, so one good example often fixes sort order, date filters or
   percentage scales.

### How many hops?

There is no blind "expand N hops" step: in this graph, 2 hops from any column already reaches most of the schema.
Each kind of hit follows a fixed, meaningful path instead:

| Search hit | Path to its table | Hops |
|---|---|---|
| Table | itself | 0 |
| Column | Column ← `HAS_COLUMN` ← Table | 1 |
| Value ("Overdue") | Value ← `HAS_VALUE` ← Column ← `HAS_COLUMN` ← Table | 2 |
| Term ("Revenue") | Term → `USES_COLUMN` → Column ← `HAS_COLUMN` ← Table, and Term → `DEFINED_ON` → Table | 2 / 1 |

Join completion then uses shortest paths over `JOINS` (allowed up to 6 hops; the longest real path here is 3:
products → invoice_lines → invoices → customers), and column selection is 1 hop (Table → `HAS_COLUMN`).

### The learning loop

Worked examples live in `backend/metadata/examples.yaml`. Answers users rate 👍 can be added to it.
This is not automatic: you run the script and check the SQL first, because a 👍 means the user liked the answer, not that
the SQL is right.

```mermaid
flowchart LR
    U["User gives 👍"]:::human --> S["add_feedback_examples.py<br/>lists new candidates"]:::code
    S --> R["<b>You review the SQL</b>"]:::human
    R --> Y["examples.yaml"]:::store
    Y --> B["build_knowledge_graph.py"]:::code
    B --> G["Knowledge graph"]:::store
    G --> A["SQL agent sees it for<br/>similar questions"]:::llm
    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#0f172a
    classDef code fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef human fill:#fef3c7,stroke:#d97706,color:#0f172a
    classDef store fill:#e0f2fe,stroke:#0284c7,color:#0f172a
    classDef done fill:#dcfce7,stroke:#16a34a,color:#0f172a
```

```bash
cd backend
uv run python scripts/add_feedback_examples.py          # review the candidates
uv run python scripts/add_feedback_examples.py --write  # append them
uv run python scripts/build_knowledge_graph.py          # put them in the graph
```

Held-out evaluation questions are never added, so the evaluation stays fair. The more the app is used and rated,
the more examples it has to learn from, without retraining any model.

Every step is recorded. In the UI, open **See every step** on an answer: the **Graph RAG retrieval** box shows the
tables picked, the join bridges, the glossary terms and the tokens saved.

**Safety net:** if Neo4j can't be reached, the app uses the full schema for that question and says so in the trace
(`GRAPH_RAG_FALLBACK_FULL=true`). The SQL validator still accepts any real table, so a table the retrieval missed
fails safely rather than being blocked.

## Results

Measured with `scripts/evaluate_retrieval.py` on questions that each have a hand-written correct SQL query. The script
first runs every correct query on the database, then works out which tables and columns it needs, then checks what
each setup retrieved. No LLM is involved, so it takes seconds.

| Setup | All needed tables | Table precision | Needed columns described in full | Avg tokens | Saving |
|---|---|---|---|---|---|
| Full schema (baseline) | 100% | 0.22 | 100% | 2,694 | – |
| Graph RAG, keyword only | 100% | 0.79 | 98% | 522 | 81% |
| **Graph RAG, keyword + vector** | **100%** | **0.88** | **98%** | **641** | **76%** |

*Tuning set: 34 questions. The rules in step 3 were developed by looking at misses on this set.*

| Setup | All needed tables | Table precision | Needed columns described in full | Avg tokens | Saving |
|---|---|---|---|---|---|
| Full schema (baseline) | 100% | 0.21 | 100% | 2,694 | – |
| Graph RAG, keyword + vector | 100% | 0.72 | 100% | 591 | 78% |

The keyword + vector rows include up to 2 worked examples (about 100 tokens), which keyword-only search can't
retrieve because examples are found by meaning.

**A bug this evaluation caught:** shipments and products can be joined two equally short ways: through the invoice
lines (the products actually shipped) or through a shared warehouse (products merely stocked there). The choice used
to be left to Neo4j's ordering and flipped after a rebuild, dropping the held-out score to 93%. Ties are now broken
by how close the bridge tables are in meaning to the question, which picks the invoice path.

*Held-out set: 14 questions written afterwards and never used for tuning. This is the fairer number.*

- **All needed tables**: the share of questions where every table the correct SQL uses was retrieved. This is the
  number that matters most: a missing table makes a correct answer impossible.
- **Table precision**: the share of retrieved tables that were actually needed. Lower means extra tables, which
  costs tokens but doesn't break anything.
- **Needed columns described in full**: the few misses are still listed by name.

**Limits to keep in mind:** 48 questions on an 8-table schema is a small test. The real benefit of Graph RAG shows on
much bigger schemas, where the full schema doesn't fit. This evaluation measures retrieval only; it does not prove the
final SQL is more accurate. The end-to-end test does that: with the small `qwen2.5:3b` model, the full schema got 7 of 14
answers right and Graph RAG 6 of 14, so with this model Graph RAG saves tokens without a clear effect on accuracy
([results](05-configuration-and-models.md)).

## How to use it

```bash
cd ~/RAG_project/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/backend

# 1. one-time: the embedding model (about 270 MB)
ollama pull nomic-embed-text

# 2. backend/.env: Neo4j details (from the credentials file Aura gave you) and the mode
#    NEO4J_URI=neo4j+s://xxxxxxxx.databases.neo4j.io
#    NEO4J_USERNAME=...
#    NEO4J_PASSWORD=...
#    NEO4J_DATABASE=...
#    SCHEMA_CONTEXT_MODE=graph_rag

# 3. build the graph (again whenever metadata/*.yaml changes)
uv run python scripts/build_knowledge_graph.py

# 4. check retrieval quality (seconds, no LLM)
uv run python scripts/evaluate_retrieval.py                 # tuning set
uv run python scripts/evaluate_retrieval.py --set holdout   # held-out set

# 5. restart the backend
uv run uvicorn app.main:app --reload --port 8000
```

To switch back to the baseline, set `SCHEMA_CONTEXT_MODE=full` and restart.

**No Neo4j?** Set `GRAPH_STORE=memory`: the same graph is built inside the backend at start-up (fine for trying it
out; Neo4j is what you'd use for a large shared catalogue).

### Settings

| Setting | Default | What it does |
|---|---|---|
| `SCHEMA_CONTEXT_MODE` | `full` | `graph_rag` turns retrieval on |
| `GRAPH_STORE` | `neo4j` | `neo4j` or `memory` |
| `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE` | – | connection details |
| `EMBEDDING_PROVIDER` | `ollama` | `ollama`, `openai`, `gemini`, or `none` (keyword search only) |
| `EMBEDDING_MODEL` | `nomic-embed-text` | e.g. `text-embedding-3-small` (OpenAI), `gemini-embedding-001` (Gemini). **Rebuild the graph after changing it.** |
| `GRAPH_RAG_SEED_K` | 15 | hits taken from each search |
| `GRAPH_RAG_MAX_TABLES` | 4 | tables picked from search evidence (named tables and join bridges come on top) |
| `GRAPH_RAG_TABLE_THRESHOLD` | 0.35 | keep tables scoring at least this share of the best table |
| `GRAPH_RAG_COLUMNS_PER_TABLE` | 3 | extra most-similar columns described per table |
| `GRAPH_RAG_FALLBACK_FULL` | `true` | use the full schema if the graph is unavailable |
| `GRAPH_RAG_EXAMPLES_K` | 2 | worked examples added to the prompt (0 turns them off) |
| `GRAPH_RAG_EXAMPLE_MIN_SCORE` | 0.85 | minimum similarity for an example to be used |

### Improving retrieval

Most misses are **vocabulary gaps**, and the fix goes in the metadata, not the code. Example from building this:
"Which brands **sell** the most units?" missed `invoice_lines`, because nothing connected "sell" to
`invoice_lines.quantity` ("Units sold"). Adding a `Units Sold` glossary term with synonyms `sell, sold, units` fixed it.

1. Run `scripts/evaluate_retrieval.py` and read the **Misses** table.
2. Improve a description or add a glossary term/synonym in `backend/metadata/`.
3. Rebuild the graph, rerun the evaluation, and check the held-out set didn't get worse.

Add new questions to `eval/questions.yaml` (with their correct SQL) as you find ones that fail.

## Files

| File | What it does |
|---|---|
| `backend/app/rag/knowledge_graph.py` | Metadata → nodes and edges (pure Python) |
| `backend/app/rag/graph_store.py` | `Neo4jGraphStore` (Cypher, full-text + vector indexes, shortest paths) and `InMemoryGraphStore` (the same in Python) |
| `backend/app/rag/retriever.py` | `GraphRAGSchemaProvider`: the 8 steps above |
| `backend/app/rag/factory.py` | Builds the store, embedder and provider from settings |
| `backend/app/llm/embeddings.py` | Embedding clients (Ollama, OpenAI, Gemini), same factory pattern as the chat models |
| `backend/scripts/build_knowledge_graph.py` | (Re)builds the graph in Neo4j |
| `backend/scripts/evaluate_retrieval.py` | Retrieval evaluation |
| `backend/scripts/evaluate_sql_accuracy.py` | End-to-end SQL accuracy with an LLM, full schema vs Graph RAG |
| `backend/metadata/examples.yaml` | Worked examples (question + correct SQL) |
| `backend/scripts/add_feedback_examples.py` | Turns 👍 answers into worked examples |
| `backend/eval/questions.yaml`, `questions_holdout.yaml` | Evaluation questions with correct SQL |
| `backend/eval/results/` | Latest evaluation reports |
| `backend/tests/test_graph_rag.py` | Tests (in-memory graph, no Neo4j or LLM needed) |
| `notebooks/knowledge_graph.ipynb` | Step-by-step graph build, properties and example queries |
