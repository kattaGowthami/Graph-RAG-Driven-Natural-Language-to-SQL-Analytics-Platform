import { useState } from "react";
import { api } from "../api";
import type { Auth } from "../types";
import DataHeap from "./DataHeap";
import { Mark } from "./TopBar";

function Frame({ children }: { children: React.ReactNode }) {
  return (
    <div className="login">
      <section className="login-pitch">
        <span className="brand">
          <Mark /> Sift
        </span>
        <h1>A mountain of data. Take just what you need.</h1>
        <p>
          Ask any SQL database a question in plain English. Sift finds the right tables, writes the SQL and gives you the
          answer with a chart.
        </p>
        <DataHeap />
      </section>
      <div className="login-side">{children}</div>
    </div>
  );
}

export default function Login({ onLogin, notice }: { onLogin: (a: Auth) => void; notice: string | null }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (signup && password !== repeat) {
      setError("The two passwords are different.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onLogin(
        await (signup ? api.signup : api.login)(username.trim(), password),
      );
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Frame>
      <form className="login-card" onSubmit={submit}>
        <h2>{signup ? "Create your account" : "Log in"}</h2>
        {notice && <p className="notice small">{notice}</p>}
        <label htmlFor="username">Username</label>
        <input
          id="username"
          autoFocus
          autoCapitalize="none"
          autoComplete="username"
          pattern="[A-Za-z0-9_.\-]{2,64}"
          title="2-64 letters, digits, _ . or -, without spaces"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
        />
        <label htmlFor="password">Password</label>
        <input
          id="password"
          type="password"
          autoComplete={signup ? "new-password" : "current-password"}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          minLength={signup ? 8 : 1}
          maxLength={128}
          required
        />
        {signup && (
          <>
            <label htmlFor="repeat">Repeat password</label>
            <input
              id="repeat"
              type="password"
              autoComplete="new-password"
              value={repeat}
              onChange={(e) => setRepeat(e.target.value)}
              required
            />
            <p className="muted small">At least 8 characters.</p>
          </>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {busy ? "Please wait…" : signup ? "Create account" : "Log in"}
        </button>
        <button
          type="button"
          className="link"
          onClick={() => {
            setMode(signup ? "login" : "signup");
            setError(null);
          }}
        >
          {signup ? "I already have an account" : "Create an account"}
        </button>
      </form>
    </Frame>
  );
}
