import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { ChangeDetail, User } from "../types";
import ChangeCard from "./ChangeCard";

export default function ChangesView({ user, enabled, onReviewed }: {
  user: User;
  enabled: boolean;
  onReviewed: () => void;
}) {
  const [filter, setFilter] = useState<"pending" | "all">("pending");
  const [changes, setChanges] = useState<ChangeDetail[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setChanges(null);
    try {
      const list = await api.listChanges(filter);
      setChanges(await Promise.all(list.map((c) => api.getChange(c.id))));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [filter]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="analytics">
      <h2>Data changes</h2>
      <p className="muted">
        {user.role === "admin"
          ? "Check the rows and the SQL, then approve, edit or reject. Nothing changes until you approve."
          : "Your requests. An admin reviews each one before anything changes."}
      </p>
      {!enabled && <p className="notice">Data changes are switched off on this server, so the app is read-only.</p>}
      <div className="tabs">
        <button className={filter === "pending" ? "active" : ""} onClick={() => setFilter("pending")}>
          Waiting
        </button>
        <button className={filter === "all" ? "active" : ""} onClick={() => setFilter("all")}>
          All
        </button>
        <button onClick={load}>Refresh</button>
      </div>
      {error && <p className="error">{error}</p>}
      {!changes && !error && <p className="muted pad">Loading…</p>}
      {changes?.length === 0 && (
        <p className="muted pad">{filter === "pending" ? "Nothing is waiting for approval." : "No requests yet."}</p>
      )}
      <div className="change-list">
        {changes?.map((c) => (
          <ChangeCard key={c.id} change={c} user={user} onChanged={onReviewed} />
        ))}
      </div>
    </div>
  );
}
