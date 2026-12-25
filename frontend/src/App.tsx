import { useCallback, useEffect, useState } from "react";
import { api, getStoredAuth, onSessionExpired, storeAuth } from "./api";
import AccountView from "./components/AccountView";
import AnalyticsView from "./components/AnalyticsView";
import ChangesView from "./components/ChangesView";
import ChatView from "./components/ChatView";
import Login from "./components/Login";
import Sidebar, { type View } from "./components/Sidebar";
import type { Auth, Health, Session, User } from "./types";

export default function App() {
  const [user, setUser] = useState<User | null>(getStoredAuth()?.user ?? null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingChanges, setPendingChanges] = useState(0);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [view, setView] = useState<View>("chat");
  const [health, setHealth] = useState<Health | null>(null);

  const refreshSessions = useCallback(async () => {
    try {
      setSessions(await api.listSessions());
    } catch {
      /* an expired login is handled by onSessionExpired; otherwise keep the current list */
    }
  }, []);

  const refreshPending = useCallback(() => {
    api.listChanges("pending").then((c) => setPendingChanges(c.length)).catch(() => undefined);
  }, []);

  useEffect(() => {
    onSessionExpired(() => {
      logout();
      setNotice("Your login has expired. Please log in again.");
    });
  }, []);

  const userId = user?.id;
  useEffect(() => {
    if (!userId) return;
    refreshSessions();
    refreshPending();
    api.whoami().then(setUser).catch(() => undefined); // picks up a role changed since the last login
    api.health().then(setHealth).catch(() => setHealth(null));
  }, [userId, refreshSessions, refreshPending]);

  function signIn(auth: Auth) {
    storeAuth(auth);
    setNotice(null);
    setUser(auth.user);
  }

  function logout() {
    storeAuth(null);
    setUser(null);
    setView("chat");
    setPendingChanges(0);
    setSessions([]);
    setActiveId(null);
  }

  if (!user) {
    return (
      <Login onLogin={signIn} notice={notice} />
    );
  }

  return (
    <div className="app">
      <Sidebar
        user={user}
        sessions={sessions}
        activeId={activeId}
        view={view}
        health={health}
        onSelect={(id) => {
          setActiveId(id);
          setView("chat");
        }}
        onNew={() => {
          setActiveId(null);
          setView("chat");
        }}
        onRename={async (id, title) => {
          await api.renameSession(id, title);
          refreshSessions();
        }}
        onDelete={async (id) => {
          await api.deleteSession(id);
          if (id === activeId) setActiveId(null);
          refreshSessions();
        }}
        pendingChanges={pendingChanges}
        onShow={setView}
        onLogout={logout}
      />
      <main className="main">
        {view === "analytics" ? (
          <AnalyticsView />
        ) : view === "changes" ? (
          <ChangesView user={user} enabled={health?.changes_enabled ?? true} onReviewed={refreshPending} />
        ) : view === "account" ? (
          <AccountView user={user} onAuth={signIn} />
        ) : (
          <ChatView
            user={user}
            health={health}
            key={activeId ?? "new"}
            sessionId={activeId}
            onSessionCreated={(id) => {
              setActiveId(id);
              refreshSessions();
              refreshPending();
            }}
            onTurnFinished={() => {
              refreshSessions();
              refreshPending();
            }}
          />
        )}
      </main>
    </div>
  );
}
