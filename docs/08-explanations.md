# 8. Explanations you can trust

A chart answers *what*. The explanation under it answers *so what*: "RapidRoute is the least reliable carrier: 68.8%
on time, 18 points below the others. Review its contract." That sentence is what a manager acts on, so it must be
**right**, **clear**, and **honest about its assumptions**.

Language models are fluent but careless with numbers: asked to summarise a table, a small model may write
"$2.4M" when the data says $24.9M, or compute a wrong percentage. This platform doesn't hope the model gets it right.
It is built so that the model **cannot quietly get numbers wrong**.

## The four layers

```mermaid
flowchart LR
    R[("Query result")]:::store --> F["<b>① Facts engine</b><br/>Python, exact"]:::code
    F --> I["<b>② Insight agent</b><br/>LLM writes"]:::llm
    I --> N{"<b>③ Number check</b>"}:::code
    N -. "a number is wrong:<br/>one retry" .-> I
    N -- "all match" --> A["<b>④ Assumptions</b><br/>read from the SQL"]:::code
    N -- "still wrong" --> W["Shown with a warning"]:::human --> A
    A --> O(["Answer"]):::done
    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#0f172a
    classDef code fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef human fill:#fef3c7,stroke:#d97706,color:#0f172a
    classDef store fill:#e0f2fe,stroke:#0284c7,color:#0f172a
    classDef done fill:#dcfce7,stroke:#16a34a,color:#0f172a
```

### ① Facts engine: the numbers are computed, not guessed

Before any LLM sees the result, Python computes the facts that make an explanation useful
(`backend/app/services/facts.py`):

| Fact | Example |
|---|---|
| Highest, lowest and average | "highest is SkyCargo Express with 93.7; lowest is RapidRoute with 68.8" |
| Gap to the rest | "RapidRoute is 18.1 below the average of the others (86.9)" |
| Share of the total (for sums and counts) | "Electronics alone is 53.1% of total margin" |
| Concentration | "the top 3 customers make up 9.4% of revenue" |
| Trend (for time series) | "from 2026-01 to 2026-11 is a change of +71.4%; biggest rise into 2026-10 (+41.7%)" |
| Outliers | "Phoenix is an outlier at 63 (average 8.3)" |

It knows that rates and averages (`on_time_pct`, `avg_days`) must not be summed or turned into shares, and that
money columns read better as "$24.9M".

### ② Insight agent: a fixed structure, only facts

The model's job changes from *"analyse this data"* (hard, error-prone) to *"choose and phrase these facts"*
(easy, reliable). It must fill a fixed structure:

| Part | What it contains |
|---|---|
| **Summary** | 1-2 sentences that answer the question directly, with the key number |
| **Key findings** | 2-4 bullets, one fact each: a comparison, a share, a trend or an outlier |
| **Why it matters · what to check next** | 1-2 practical bullets, no new numbers |
| **Follow-up questions** | 3 natural next questions, clickable |

Its instructions say: use only numbers from FACTS or DATA, copy them as written, never calculate. Because the output is
a typed Pydantic model, the UI always gets the same shape.

### ③ Number check: every number is verified

After the model writes, `backend/app/services/number_verification.py` reads every number in the text ("$24.9M", "68.8%",
"1,234") and checks it against the query result and the computed facts, allowing normal rounding and K/M/B
shorthand. Counts like "top 3" and years are ignored.

- **All numbers match** → the answer shows **✓ 4 numbers checked against the data**.
- **A number matches nothing** (e.g. "$2.4M" when the data says $24.9M) → the model gets **one retry** with the
  list of bad numbers.
- **Still wrong after the retry** → the answer is shown with a warning: **⚠ Could not verify $2.4M against the
  data**. The user is told, rather than misled.

Every check is recorded in the agent trace (numbers checked, unverified numbers, the retry).

### ④ Assumptions: what the answer took for granted

Most wrong answers aren't errors; they're silent assumptions. "Revenue" with or without tax? Which dates? Were
cancelled invoices excluded? The platform reads the SQL itself (with `sqlglot`, no LLM) and lists them under every
answer (`backend/app/services/assumptions.py`):

> **This answer assumed:**
> - Data from: customers, invoices.
> - 'overdue_amount' = sum of total amount.
> - Only rows where status is one of 'Overdue', 'Partially Paid'; due date is before CAST('2026-11-30' AS DATE).
> - 'Overdue Invoice' means: An invoice not fully paid whose due date has passed.

A finance user immediately sees "sum of *total* amount (including tax), not the amount still *owed*" and can ask
again more precisely. Under the same expander, the computed facts are listed, so anyone can see where each number came
from.

## Asking about an answer

Users don't only ask new questions; they ask about what they just saw:

- "Why is RapidRoute so low?"
- "Explain this chart"
- "What does this SQL do?"
- "Which month grew the most?"

The router recognises these (intent `about_previous_result`) and the **explain_previous** step answers from the
previous result (its rows, SQL, chart and explanation) **without running a new query**. The same facts engine and
number check apply. Follow-ups that change the data ("now only for 2025", "split by region") still run a new query,
with the question rewritten to stand on its own.

## Getting better explanations: what moves the needle

In order of impact:

1. **A stronger model.** Bigger models notice more and phrase better. Locally, `qwen2.5-coder:7b` or `qwen3.5:4b`
   beat the 3B model (see [Configuration and models](05-configuration-and-models.md#which-free-local-model)); a free
   Gemini or Groq key is a step up again. The four layers make even small models safe, because wrong numbers are
   caught.
2. **Better metadata.** Explanations use the same business language as the glossary. Clear table and column
   descriptions and glossary definitions ("Revenue = billed amount excluding cancelled invoices") flow straight into
   the assumptions and the wording.
3. **More facts.** A new kind of fact in `facts.py` (e.g. year-over-year comparison) immediately improves every
   explanation, and it is exact by construction.
4. **Feedback.** Thumbs-down with a category ("bad insight") shows where explanations fail; the analytics page tracks
   the thumbs-up rate per model.

## Why this matters

| Without these layers | With them |
|---|---|
| "Revenue was $2.4M" (really $24.9M), stated confidently | Caught by the number check, retried, flagged if still wrong |
| The model sums percentages or averages averages | Facts are computed in Python, with rules for rates vs totals |
| Silent assumptions (tax included? cancelled excluded?) | Listed under every answer, read from the SQL itself |
| "Explain this chart" runs a new, different query | Answered from the result the user is looking at |
| Trust depends on the model | Trust comes from checks that work with any model |

## Files

| File | Role |
|---|---|
| `backend/app/services/facts.py` | Facts engine |
| `backend/app/services/number_verification.py` | Number verification |
| `backend/app/services/assumptions.py` | Assumptions from SQL + glossary |
| `backend/app/graph/nodes.py` (`insight_agent`, `explain_previous`) | The agents, retry and wiring |
| `backend/app/graph/prompts.py` (`INSIGHT_*`, `FOLLOW_UP_*`) | Their instructions |
| `backend/app/schemas/agents.py` (`InsightDraft`, `InsightReport`, `FollowUpAnswer`) | Typed outputs |
| `frontend/src/components/AssistantAnswer.tsx` | Badge, assumptions and facts in the UI |
| `backend/tests/test_explanations.py` | Tests for all of the above |
