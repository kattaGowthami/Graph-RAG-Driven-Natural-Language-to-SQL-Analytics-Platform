import { useState } from "react";
import { api } from "../api";
import type { User } from "../types";

export default function Login({ onLogin }: { onLogin: (u: User) => void }) {
  const [username, setUsername] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onLogin(await api.login(username.trim()));
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <form className="login-card" onSubmit={submit}>
        <h1>Graph RAG–Driven NL → SQL Analytics</h1>
        <p className="muted">
          Ask questions about the supply chain data in plain English. Agents write the SQL, run it, chart it and
          explain it.
        </p>
        <label htmlFor="username">Username</label>
        <input
          id="username"
          autoFocus
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          placeholder="e.g. gowthami"
          pattern="[A-Za-z0-9_.\-]{2,64}"
          title="2-64 letters, digits, _ . -"
          required
        />
        <button className="primary" disabled={busy || username.trim().length < 2}>
          {busy ? "Signing in…" : "Continue"}
        </button>
        {error && <p className="error">{error}</p>}
        <p className="muted small">Local demo login: a new username creates a new user.</p>
      </form>
    </div>
  );
}
