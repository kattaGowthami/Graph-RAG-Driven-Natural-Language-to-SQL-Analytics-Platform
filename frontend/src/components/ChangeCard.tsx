import { useState } from "react";
import { api } from "../api";
import type { Change, ChangeDetail, User } from "../types";

type Row = Record<string, unknown>;

const STATUS: Record<Change["status"], string> = {
  pending: "Waiting for approval",
  applying: "Being applied",
  applied: "Applied",
  rejected: "Rejected",
  cancelled: "Cancelled",
  failed: "Failed, nothing changed",
};

const show = (v: unknown) => (v === null || v === undefined ? "empty" : String(v));

/** Updates show only the record's first columns and the changed ones; inserts and deletes show whole rows. */
function RowDiff({ change }: { change: Change }) {
  const { before_rows: before, after_rows: after, operation } = change;
  const rows: Row[] = operation === "delete" ? before : after;
  if (!rows.length) return null;
  const all = change.columns;
  const changed = (col: string) =>
    operation === "update" && after.some((r, i) => show(before[i]?.[col]) !== show(r[col]));
  const cols = operation === "update" ? all.filter((c, i) => i < 2 || changed(c)) : all;
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className={`diff-${operation}`}>
              {cols.map((c) => {
                const was = before[i]?.[c];
                const differs = operation === "update" && show(was) !== show(r[c]);
                return (
                  <td key={c}>
                    {differs ? (
                      <>
                        <del>{show(was)}</del> → <ins>{show(r[c])}</ins>
                      </>
                    ) : (
                      show(r[c])
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface Props {
  change: Change;
  user: User;
  onChanged?: (c: ChangeDetail) => void;
}

export default function ChangeCard({ change: initial, user, onChanged }: Props) {
  const [change, setChange] = useState<Change | ChangeDetail>(initial);
  const [draft, setDraft] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pending = change.status === "pending";
  const reviewer = user.role === "admin";
  const blocked = "approval_blocked" in change ? change.approval_blocked : null;
  const mine = change.requested_by === user.id;

  async function run(action: () => Promise<ChangeDetail>) {
    setBusy(true);
    setError(null);
    try {
      const c = await action();
      setChange(c);
      setDraft(null);
      onChanged?.(c);
    } catch (e) {
      setError((e as Error).message);
      // someone else may have acted on it, or the data moved on: show the current version
      api.getChange(change.id).then(setChange).catch(() => undefined);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card change">
      <div className="change-head">
        <span className={`pill ${change.status}`}>{STATUS[change.status]}</span>
        <strong>
          {change.operation.toUpperCase()} {change.target_table}
        </strong>
        <span className="muted small">
          {change.affected_rows} row{change.affected_rows === 1 ? "" : "s"} · asked by {change.requested_by_name}
          {change.edited && " · SQL edited by a reviewer"}
        </span>
      </div>
      <p>{change.request_text}</p>
      {change.explanation && <p className="muted small">AI explanation: {change.explanation}</p>}

      <RowDiff change={change} />

      {draft === null ? (
        <pre className="sql">{change.sql}</pre>
      ) : (
        <textarea
          className="sql-edit"
          aria-label="Edit SQL"
          spellCheck={false}
          rows={Math.max(5, draft.split("\n").length + 1)}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
      )}
      {change.error && <p className="error">{change.error}</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {pending && draft !== null && (
        <div className="change-actions">
          <button
            className="primary"
            disabled={busy || !draft.trim()}
            onClick={() => run(() => api.editChange(change.id, draft, change.revision))}
          >
            {busy ? "Checking…" : "Check and preview"}
          </button>
          <button className="link" disabled={busy} onClick={() => setDraft(null)}>
            Discard edit
          </button>
          <span className="muted small">This only refreshes the preview. You still approve it afterwards.</span>
        </div>
      )}
      {pending && draft === null && (reviewer || mine) && (
        <div className="change-actions">
          {reviewer && (
            <>
              <button
                className="primary"
                disabled={busy || blocked !== null}
                onClick={() => run(() => api.approveChange(change.id, change.revision, note || null))}
              >
                {busy ? "Working…" : "Approve and apply"}
              </button>
              <button className="secondary" disabled={busy} onClick={() => setDraft(change.sql)}>
                Edit SQL
              </button>
              <button
                className="secondary danger"
                disabled={busy}
                onClick={() => run(() => api.rejectChange(change.id, note || null))}
              >
                Reject
              </button>
              <input
                aria-label="Note"
                placeholder="Note (optional)"
                maxLength={2000}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
            </>
          )}
          {mine && (
            <button className="link" disabled={busy} onClick={() => run(() => api.cancelChange(change.id))}>
              Cancel my request
            </button>
          )}
        </div>
      )}

      {pending && reviewer && blocked && <p className="notice small">{blocked}</p>}

      {"events" in change && (
        <details className="small">
          <summary className="muted">History</summary>
          <ul className="history">
            {change.events.map((e, i) => (
              <li key={i}>
                {new Date(e.created_at).toLocaleString()} · <strong>{e.actor}</strong> {e.action.replace("_", " ")}
                {e.note && `: ${e.note}`}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
