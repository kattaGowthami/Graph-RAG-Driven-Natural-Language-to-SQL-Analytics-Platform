import { useState } from "react";
import type { Message } from "../types";
import ChartView from "./ChartView";
import DataTable from "./DataTable";
import FeedbackBar from "./FeedbackBar";
import TraceDrawer from "./TraceDrawer";

type Tab = "chart" | "table" | "sql";

interface Props {
  message: Message;
  onAsk: (q: string) => void;
  /** Answer still streaming: parts (table, chart, insights) appear as they arrive. */
  live?: boolean;
}

export default function AssistantAnswer({ message, onAsk, live = false }: Props) {
  const r = message.result;
  const hasData = (r?.status === "success" || (live && r?.status === "running")) && (r?.columns.length ?? 0) > 0;
  const chartPending = live && hasData && !r?.chart;
  const canChart = hasData && ((r?.chart && r.chart.chart_type !== "table") || chartPending);
  // null = automatic: chart if available, else table, else SQL (follows streamed updates)
  const [chosenTab, setTab] = useState<Tab | null>(null);
  const tab: Tab = chosenTab ?? (canChart && !chartPending ? "chart" : hasData ? "table" : "sql");
  const [showTrace, setShowTrace] = useState(false);

  if (!r) return <div className="card">{message.content}</div>;

  if (r.status === "answered") {
    return (
      <div className="card">
        <p>{message.content}</p>
      </div>
    );
  }

  return (
    <div className="card answer">
      {r.status === "failed" ? (
        <p className="error">{message.content}</p>
      ) : live && !r.insights ? (
        <p className="summary muted">
          <span className="spinner inline" /> Generating insights…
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
        </>
      )}

      {(hasData || r.sql) && (
        <>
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
        </>
      )}

      {r.insights && r.insights.recommendations.length > 0 && (
        <div className="recs">
          <strong>Recommendations</strong>
          <ul>
            {r.insights.recommendations.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
          </ul>
        </div>
      )}

      {!live && r.insights && r.insights.follow_up_questions.length > 0 && (
        <div className="followups">
          {r.insights.follow_up_questions.map((q) => (
            <button key={q} onClick={() => onAsk(q)}>
              {q}
            </button>
          ))}
        </div>
      )}

      {!live && (
      <div className="answer-footer">
        <FeedbackBar runId={r.run_id} initial={r.feedback} />
        <span className="muted small">
          {r.latency_ms != null && `${(r.latency_ms / 1000).toFixed(1)}s`}
          {r.sql_attempts > 1 && ` · ${r.sql_attempts} SQL attempts`}
        </span>
        <button className="link small" onClick={() => setShowTrace(true)}>
          Agent trace
        </button>
      </div>
      )}
      {showTrace && <TraceDrawer runId={r.run_id} onClose={() => setShowTrace(false)} />}
    </div>
  );
}
