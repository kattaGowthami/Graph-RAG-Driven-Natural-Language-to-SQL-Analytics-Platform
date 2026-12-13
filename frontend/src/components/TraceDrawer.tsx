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

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()} aria-label="Agent trace">
        <header>
          <h3>Agent trace</h3>
          <button className="link" onClick={onClose}>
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
            <ol className="trace-steps">
              {run.steps.map((s) => (
                <li key={s.id} className={s.status === "error" ? "err" : ""}>
                  <button className="trace-row" onClick={() => setOpen(open === s.id ? null : s.id)}>
                    <span className="grow">
                      {s.status === "error" ? "⚠" : "✓"} <b>{s.node}</b>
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
