import { useCallback, useEffect, useState } from "react";
import { api, getStoredUser, storeUser } from "./api";
import AnalyticsView from "./components/AnalyticsView";
import ChatView from "./components/ChatView";
import Login from "./components/Login";
import Sidebar from "./components/Sidebar";
import type { Health, Session, User } from "./types";

type View = "chat" | "analytics";

export default function App() {
  const [user, setUser] = useState<User | null>(getStoredUser());
  const [sessions, setSessions] = useState<Session[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [view, setView] = useState<View>("chat");
  const [health, setHealth] = useState<Health | null>(null);

  const refreshSessions = useCallback(async () => {
    try {
      setSessions(await api.listSessions());
    } catch (e) {
      if (String(e).startsWith("Error: 401")) logout();
    }
  }, []);

  useEffect(() => {
    if (!user) return;
    refreshSessions();
    api.health().then(setHealth).catch(() => setHealth(null));
  }, [user, refreshSessions]);

  function logout() {
    storeUser(null);
    setUser(null);
    setSessions([]);
    setActiveId(null);
  }

  if (!user) {
    return (
      <Login
        onLogin={(u) => {
          storeUser(u);
          setUser(u);
        }}
      />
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
        onShowAnalytics={() => setView("analytics")}
        onLogout={logout}
      />
      <main className="main">
        {view === "analytics" ? (
          <AnalyticsView />
        ) : (
          <ChatView
            key={activeId ?? "new"}
            sessionId={activeId}
            onSessionCreated={(id) => {
              setActiveId(id);
              refreshSessions();
            }}
            onTurnFinished={refreshSessions}
          />
        )}
      </main>
    </div>
  );
}
