import { useCallback, useEffect, useState } from "react";
import { api, getStoredAuth, onSessionExpired, storeAuth } from "./api";
import AccountView from "./components/AccountView";
import AnalyticsView from "./components/AnalyticsView";
import ChangesView from "./components/ChangesView";
import ChatView from "./components/ChatView";
import Login from "./components/Login";
import PeopleView from "./components/PeopleView";
import Sidebar, { type View } from "./components/Sidebar";
import TopBar from "./components/TopBar";
import type { Auth, Health, Session, User } from "./types";

export default function App() {
  const [user, setUser] = useState<User | null>(getStoredAuth()?.user ?? null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingChanges, setPendingChanges] = useState(0);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [view, setView] = useState<View>("chat");
  const [health, setHealth] = useState<Health | null>(null);
  const [openCount, setOpenCount] = useState(0); // a new number gives a fresh page
  const [page, setPage] = useState<number | null>(null); // which question of the open analysis; null = the newest
  const [questions, setQuestions] = useState<string[]>([]); // of the open analysis
  const [focusRun, setFocusRun] = useState<string | null>(null);
  const [listOpen, setListOpen] = useState(false); // small screens only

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
    api.whoami().then(updateUser).catch(() => undefined); // picks up a role changed since the last login
    api.health().then(setHealth).catch(() => setHealth(null));
  }, [userId, refreshSessions, refreshPending]);

  function signIn(auth: Auth) {
    storeAuth(auth);
    setNotice(null);
    setUser(auth.user);
  }

  function updateUser(u: User) {
    const auth = getStoredAuth();
    if (auth) storeAuth({ ...auth, user: u });
    setUser(u);
  }

  function show(v: View) {
    setView(v);
    setListOpen(false);
  }

  function openSession(id: string | null, runId: string | null = null) {
    if (id !== activeId) setQuestions([]);
    if (id === null || id !== activeId || runId) setOpenCount((n) => n + 1);
    setPage(null);
    setFocusRun(runId);
    setActiveId(id);
    show("chat");
  }

  function logout() {
    storeAuth(null);
    setUser(null);
    setView("chat");
    setPendingChanges(0);
    setSessions([]);
    openSession(null);
  }

  if (!user) {
    return (
      <Login onLogin={signIn} notice={notice} />
    );
  }

  return (
    <div className="app">
      <TopBar user={user} view={view} health={health} pendingChanges={pendingChanges} onShow={show}
        onToggleList={() => {
          setListOpen(view === "chat" ? !listOpen : true);
          setView("chat");
        }}
        onLogout={logout} />
      <div className="body">
      {view === "chat" && sessions.length > 0 && (
      <Sidebar
        sessions={sessions}
        activeId={activeId}
        open={listOpen}
        questions={questions}
        page={page}
        onPage={(i) => {
          setPage(i);
          setListOpen(false);
        }}
        onSelect={(id) => openSession(id)}
        onOpenPast={(a) => openSession(a.session_id, a.run_id)}
        onNew={() => openSession(null)}
        onRename={async (id, title) => {
          await api.renameSession(id, title);
          refreshSessions();
        }}
        onDelete={async (id) => {
          await api.deleteSession(id);
          if (id === activeId) openSession(null);
          refreshSessions();
        }}
      />
      )}
      <main className="main">
        {view === "analytics" ? (
          <AnalyticsView />
        ) : view === "changes" ? (
          <ChangesView user={user} enabled={health?.changes_enabled ?? true} onReviewed={refreshPending} />
        ) : view === "people" && user.role === "admin" ? (
          <PeopleView user={user} />
        ) : view === "account" ? (
          <AccountView user={user} onAuth={signIn} />
        ) : (
          <ChatView
            user={user}
            health={health}
            key={openCount}
            sessionId={activeId}
            page={page}
            onPage={setPage}
            onQuestions={setQuestions}
            focusRun={focusRun}
            onOpenPast={(a) => openSession(a.session_id, a.run_id)}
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
    </div>
  );
}
