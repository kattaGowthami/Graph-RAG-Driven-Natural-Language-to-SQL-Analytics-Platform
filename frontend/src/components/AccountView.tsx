import { useState } from "react";
import { api } from "../api";
import type { Auth, User } from "../types";
import { ROLE_HELP } from "./PeopleView";

export default function AccountView({ user, onAuth }: {
  user: User;
  onAuth: (a: Auth) => void;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  async function changePassword(e: React.FormEvent) {
    e.preventDefault();
    try {
      onAuth(await api.changePassword(current, next));
      setCurrent("");
      setNext("");
      setMessage({ ok: true, text: "Password changed. Your other devices were logged out." });
    } catch (err) {
      setMessage({ ok: false, text: (err as Error).message });
    }
  }

  return (
    <div className="analytics">
      <h2>Account</h2>
      <p>
        {user.display_name} · <strong>{user.username}</strong> · {user.role}: {ROLE_HELP[user.role]}
      </p>

      <section>
        <h3>Change password</h3>
        <form className="inline-form" onSubmit={changePassword}>
          <input type="password" aria-label="Current password" placeholder="Current password" required
            autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
          <input type="password" aria-label="New password" placeholder="New password (8+ characters)" required
            minLength={8} maxLength={128} autoComplete="new-password" value={next}
            onChange={(e) => setNext(e.target.value)} />
          <button className="primary">Change password</button>
        </form>
        {message && <p className={message.ok ? "ok-text" : "error"}>{message.text}</p>}
      </section>
    </div>
  );
}
