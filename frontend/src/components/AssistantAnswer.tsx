import { useState } from "react";
import type { PastAnswer, InsightReport, Message, User } from "../types";
import ChangeCard from "./ChangeCard";
import ChartView from "./ChartView";
import DataTable from "./DataTable";
import FeedbackBar from "./FeedbackBar";
import { FinishedRoute } from "./RouteLine";
import PastAnswers from "./PastAnswers";
import TraceDrawer from "./TraceDrawer";

type Tab = "chart" | "table" | "sql";

interface Props {
  message: Message;
  user: User;
  onAsk: (q: string) => void;
  onOpenPast: (a: PastAnswer) => void;
  /** Answer still streaming: parts (table, chart, insights) appear as they arrive. */
  live?: boolean;
}

export default function AssistantAnswer({ message, user, onAsk, onOpenPast, live = false }: Props) {
  const r = message.result;
  const hasData = (r?.status === "success" || (live && r?.status === "running")) && (r?.columns.length ?? 0) > 0;
  const chartPending = live && hasData && !r?.chart;
  const canChart = hasData && ((r?.chart && r.chart.chart_type !== "table") || chartPending);
  // null = automatic: chart if available, else table, else SQL (follows streamed updates)
  const [chosenTab, setTab] = useState<Tab | null>(null);
  const tab: Tab = chosenTab ?? (canChart && !chartPending ? "chart" : hasData ? "table" : "sql");
  const [showTrace, setShowTrace] = useState(false);

  if (!r) return <div className="card reply">{message.content}</div>;

  if (r.status === "pending_change" && r.change) {
    return (
      <div>
        {r.change.status === "pending" && <p className="prewrap">{message.content}</p>}
        <ChangeCard change={r.change} user={user} />
      </div>
    );
  }

  if (r.intent === "recall_past") {
    return (
      <div>
        <p className="past-intro prewrap">{message.content}</p>
        <PastAnswers answers={r.past_answers ?? []} onOpen={onOpenPast} onAsk={onAsk} />
      </div>
    );
  }

  if (r.status === "answered" || r.status === "clarification") {
    return (
      <div className="card reply">
        <p className="prewrap">{message.content}</p>
      </div>
    );
  }

  return (
    <div className="answer">
      {!live && (
        <div className="route-row">
          <FinishedRoute ok={r.status !== "failed"} attempts={r.sql_attempts} rows={r.row_count} />
          <button className="secondary small" onClick={() => setShowTrace(true)}>
            See every step{r.latency_ms != null && ` · ${(r.latency_ms / 1000).toFixed(1)}s`}
          </button>
        </div>
      )}
      <div className={`report ${hasData || r.sql ? "" : "single"}`}>
      {(hasData || r.sql) && (
        <section className="evidence card" aria-label="Evidence">
          <div className="tabs" role="tablist">
            {canChart && (
              <button role="tab" className={tab === "chart" ? "active" : ""} onClick={() => setTab("chart")}>
                Chart
              </button>
            )}
            {hasData && (
              <button role="tab" className={tab === "table" ? "active" : ""} onClick={() => setTab("table")}>
                Table ({r.row_count?.toLocaleString()} rows)
              </button>
            )}
            {r.sql && (
              <button role="tab" className={tab === "sql" ? "active" : ""} onClick={() => setTab("sql")}>
                SQL
              </button>
            )}
          </div>
          <div className="tab-body">
            {tab === "chart" && canChart && r.chart && <ChartView spec={r.chart} columns={r.columns} rows={r.rows} />}
            {tab === "chart" && chartPending && (
              <p className="muted">
                <span className="spinner inline" /> Designing chart…
              </p>
            )}
            {tab === "table" && hasData && <DataTable columns={r.columns} rows={r.rows} />}
            {tab === "sql" && r.sql && <pre className="sql">{r.sql}</pre>}
          </div>
        </section>
      )}

      <section className="reading" aria-label="Explanation">
      {r.status === "failed" ? (
        <p className="error">{message.content}</p>
      ) : live && !r.insights ? (
        <p className="summary muted">
          <span className="spinner inline" /> Writing the explanation…
        </p>
      ) : (
        <>
          <p className="summary">{r.insights?.summary ?? message.content}</p>
          {r.insights && r.insights.key_findings.length > 0 && (
            <ul className="findings">
              {r.insights.key_findings.map((f, i) => (
                <li key={i}>{f}</li>
              ))}
            </ul>
          )}
          {r.insights && <VerifiedBadge insights={r.insights} />}
        </>
      )}

      {r.insights && r.insights.recommendations.length > 0 && (
        <div className="recs">
          <strong>Why it matters · what to check next</strong>
          <ul>
            {r.insights.recommendations.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </div>
      )}

      {r.insights && (r.insights.assumptions?.length || r.insights.facts?.length) ? (
        <details className="assumptions small">
          <summary>Assumptions and how the numbers were calculated</summary>
          {!!r.insights.assumptions?.length && (
            <>
              <div className="muted">This answer assumed:</div>
              <ul>
                {r.insights.assumptions.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </>
          )}
          {!!r.insights.facts?.length && (
            <>
              <div className="muted">Facts computed exactly from the result (the explanation may only use these):</div>
              <ul>
                {r.insights.facts.map((f, i) => (
                  <li key={i}>{f}</li>
                ))}
              </ul>
            </>
          )}
        </details>
      ) : null}

      </section>
      </div>

      {!live && r.insights && r.insights.follow_up_questions.length > 0 && (
        <section className="followups">
          <h3>Ask next</h3>
          {r.insights.follow_up_questions.map((q) => (
            <button key={q} onClick={() => onAsk(q)}>
              {q}
            </button>
          ))}
        </section>
      )}
      {!live && (
        <div className="answer-footer">
          <span className="muted small">Was this right?</span>
          <FeedbackBar runId={r.run_id} initial={r.feedback} />
        </div>
      )}
      {showTrace && <TraceDrawer runId={r.run_id} onClose={() => setShowTrace(false)} />}
    </div>
  );
}

/** "✓ 4 numbers checked against the data", or a warning listing the numbers that matched nothing. */
function VerifiedBadge({ insights }: { insights: InsightReport }) {
  const bad = insights.unverified_numbers ?? [];
  if (bad.length) {
    return (
      <p className="verify warn small">
        ⚠ Could not verify {bad.join(", ")} against the data. Check the table before relying on {bad.length > 1 ? "them" : "it"}.
      </p>
    );
  }
  if (!insights.numbers_checked) return null;
  return (
    <p className="verify ok small" title="Every number in this explanation matches the query result or a fact computed from it.">
      ✓ {insights.numbers_checked} number{insights.numbers_checked > 1 ? "s" : ""} checked against the data
    </p>
  );
}
