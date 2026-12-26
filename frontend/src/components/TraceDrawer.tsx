import { useEffect, useState } from "react";
import { api } from "../api";
import type { RunDetail } from "../types";

export default function TraceDrawer({ runId, onClose }: { runId: string; onClose: () => void }) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    api.getRun(runId).then(setRun).catch((e) => setError(String(e)));
  }, [runId]);

  useEffect(() => {
    const close = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [onClose]);

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()} aria-label="Agent trace">
        <header>
          <h3>Every step of this answer</h3>
          <button className="link" aria-label="Close" autoFocus onClick={onClose}>
            ✕
          </button>
        </header>
        {error && <p className="error">{error}</p>}
        {run && (
          <>
            <div className="trace-summary small">
              <div>
                <b>Status</b> {run.status}
              </div>
              <div>
                <b>Latency</b> {run.latency_ms != null ? `${(run.latency_ms / 1000).toFixed(2)}s` : "—"}
              </div>
              <div>
                <b>Tokens</b> {run.prompt_tokens.toLocaleString()} in / {run.completion_tokens.toLocaleString()} out
              </div>
              <div>
                <b>SQL attempts</b> {run.sql_attempts}
              </div>
              <div>
                <b>Schema context</b> {run.schema_context_mode ?? "—"}
                {run.schema_context_chars ? ` · ~${Math.round(run.schema_context_chars / 4).toLocaleString()} tokens` : ""}
              </div>
            </div>
            <RetrievalSummary run={run} />
            <ol className="trace-steps">
              {run.steps.map((s) => (
                <li key={s.id} className={s.status === "error" ? "err" : s.status === "fallback" ? "warn" : ""}>
                  <button className="trace-row" onClick={() => setOpen(open === s.id ? null : s.id)}>
                    <span className="grow">
                      {s.status === "ok" ? "✓" : "⚠"} <b>{s.node}</b>
                      {s.attempt ? <span className="muted"> #{s.attempt}</span> : null}
                    </span>
                    <span className="muted small">
                      {s.model ?? s.agent} · {s.latency_ms} ms
                      {s.prompt_tokens != null && ` · ${s.prompt_tokens}/${s.completion_tokens} tok`}
                    </span>
                  </button>
                  {open === s.id && (
                    <div className="trace-detail">
                      {s.error && <p className="error small">{s.error}</p>}
                      {s.input && (
                        <>
                          <div className="muted small">input</div>
                          <pre>{JSON.stringify(s.input, null, 2)}</pre>
                        </>
                      )}
                      {s.output && (
                        <>
                          <div className="muted small">output</div>
                          <pre>{JSON.stringify(s.output, null, 2)}</pre>
                        </>
                      )}
                    </div>
                  )}
                </li>
              ))}
            </ol>
          </>
        )}
      </aside>
    </div>
  );
}

interface Retrieval {
  tables?: string[];
  bridge_tables?: string[];
  joins?: string[];
  terms?: string[];
  columns?: Record<string, string[]>;
  approx_tokens?: number;
  full_schema_approx_tokens?: number;
  reduction_pct?: number | null;
  search?: string;
  retrieval_ms?: number;
  warnings?: string[];
  fallback_reason?: string;
}

/** What Graph RAG picked for this question: tables, joins, glossary terms and the prompt size saved. */
function RetrievalSummary({ run }: { run: RunDetail }) {
  const step = run.steps.find((s) => s.node === "load_schema_context");
  const r = (step?.output ?? {}) as Retrieval;
  if (step?.error || r.fallback_reason) {
    return <p className="retrieval warn small">⚠ {step?.error ?? r.fallback_reason}</p>;
  }
  if (!r.columns) return null; // full-schema mode: nothing to explain
  const bridges = new Set(r.bridge_tables ?? []);
  return (
    <section className="retrieval small">
      <div className="retrieval-head">
        <b>Graph RAG retrieval</b>
        <span className="muted">
          {r.search} · {r.retrieval_ms} ms · ~{r.approx_tokens?.toLocaleString()} tokens vs{" "}
          {r.full_schema_approx_tokens?.toLocaleString()} for the full schema
          {r.reduction_pct != null && ` (−${r.reduction_pct}%)`}
        </span>
      </div>
      <div className="chips">
        {(r.tables ?? []).map((t) => (
          <span key={t} className="chip" title={(r.columns?.[t] ?? []).join(", ")}>
            {t}
            {bridges.has(t) && <span className="muted"> (join bridge)</span>}
          </span>
        ))}
      </div>
      {!!r.joins?.length && <div className="muted">Joins: {r.joins.join(" · ")}</div>}
      {!!r.terms?.length && <div className="muted">Glossary: {r.terms.join(", ")}</div>}
      {r.warnings?.map((w) => (
        <div key={w} className="warn">
          ⚠ {w}
        </div>
      ))}
    </section>
  );
}
