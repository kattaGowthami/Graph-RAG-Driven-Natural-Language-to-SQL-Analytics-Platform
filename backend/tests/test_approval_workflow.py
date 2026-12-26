"""Login, roles and the whole approval flow over HTTP, on a real PostgreSQL.

These tests add users and change rows, so they never use the databases in backend/.env. They are skipped unless all
four addresses of a throwaway server are given:
  TEST_APP_DATABASE_URL, TEST_DOMAIN_ADMIN_URL, TEST_DOMAIN_READONLY_URL, TEST_DOMAIN_WRITE_URL
The LLM is not needed."""

import os
import threading
import time
import uuid

import pytest

URLS = ("APP_DATABASE_URL", "DOMAIN_ADMIN_URL", "DOMAIN_READONLY_URL", "DOMAIN_WRITE_URL")
if not all(os.environ.get(f"TEST_{name}") for name in URLS):
    pytest.skip("needs throwaway databases (TEST_*_URL)", allow_module_level=True)

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.datasources import get_datasource
from app.datasources.change_writer import get_change_writer
from app.db import app_db
from app.db.app_db import session_scope
from app.db.models import QueryRun, User
from app.main import app
from app.schemas.agents import ChangeProposal
from app.schemas.api import StreamEvent
from app.services import auth, chat_service
from app.services.change_requests import _preview, plan_change, save_proposal
from app.services.reference_date import clear_as_of_cache, get_as_of

PW = "correct horse"


def _clear_caches():
    for cached in (get_settings, get_change_writer, get_datasource, app_db.get_engine, app_db._session_factory,
                   auth._secret):
        cached.cache_clear()
    clear_as_of_cache()


@pytest.fixture(scope="module", autouse=True)
def throwaway_databases():
    """Point the app at the TEST_* databases for this file only."""
    with pytest.MonkeyPatch.context() as mp:
        for name in URLS:
            mp.setenv(name, os.environ[f"TEST_{name}"])
        mp.setenv("ALLOW_SELF_APPROVAL", "false")
        mp.setenv("DATA_AS_OF", "auto")
        _clear_caches()
        assert get_settings().app_database_url == os.environ["TEST_APP_DATABASE_URL"]
        write("UPDATE supply_chain.customers SET credit_limit = 1000 WHERE customer_id IN (1, 2, 3, 4)")
        yield
    _clear_caches()


@pytest.fixture(scope="module")
def client(throwaway_databases):
    with TestClient(app) as c:
        yield c


def person(client, role="viewer"):
    name = f"{role}_{uuid.uuid4().hex[:8]}"
    r = client.post("/api/auth/signup", json={"username": name, "password": PW})
    assert r.status_code == 201 and r.json()["user"]["role"] == "viewer"
    uid = uuid.UUID(r.json()["user"]["id"])
    with session_scope() as db:
        db.get(User, uid).role = role
    return {"id": uid, "name": name, "h": {"Authorization": f"Bearer {r.json()['token']}"}}


def limit_of(cid):
    with get_change_writer().engine.connect() as c:
        return float(c.execute(text(f"SELECT credit_limit FROM supply_chain.customers WHERE customer_id={cid}"))
                     .scalar_one())


def write(sql):
    with get_change_writer().engine.begin() as c:
        c.execute(text(sql))


def propose(client, user, sql):
    plan = plan_change(sql)
    p = _preview(plan)
    with session_scope() as db:
        chat = chat_service.ChatSession(user_id=user["id"], title="t")
        db.add(chat)
        db.flush()
        run = QueryRun(user_id=user["id"], session_id=chat.id, question="q", status="pending_change")
        db.add(run)
        db.flush()
        change = save_proposal(db, ChangeProposal(
            operation=plan.operation, table=plan.table, sql=plan.sql, explanation="", affected_rows=p.affected,
            before_rows=p.before, after_rows=p.after), run_id=run.id, user_id=user["id"], request_text="q")
        cid = change.id
    return client.get(f"/api/changes/{cid}", headers=user["h"]).json()


def test_login_rules(client):
    u = person(client)
    assert client.get("/api/sessions", headers=u["h"]).status_code == 200
    assert client.get("/api/sessions").status_code == 401
    assert client.get("/api/sessions", headers={"X-User-Id": str(u["id"])}).status_code == 401  # the old way in
    assert client.get("/api/sessions", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert client.post("/api/auth/signup", json={"username": u["name"], "password": PW}).status_code == 409
    assert client.post("/api/auth/signup", json={"username": "short", "password": "abc"}).status_code == 422
    assert client.post("/api/auth/login", json={"username": u["name"].upper(), "password": PW}).status_code == 200
    r = client.post("/api/auth/password", headers=u["h"],
                    json={"current_password": PW, "new_password": "another good one"})
    assert r.status_code == 200
    assert client.get("/api/users/me", headers=u["h"]).status_code == 401  # old token is dead
    for _ in range(8):
        assert client.post("/api/auth/login", json={"username": u["name"], "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": u["name"], "password": "wrong"}).status_code == 429


def test_username_rules(client):
    for bad in ("a", "ana lee", "ana@shop.com", "x" * 65):
        assert client.post("/api/auth/signup", json={"username": bad, "password": PW}).status_code == 422
    name = f"Ana.{uuid.uuid4().hex[:8]}"
    user = client.post("/api/auth/signup", json={"username": name, "password": PW}).json()["user"]
    assert user["username"] == name.lower()


def test_account_without_a_password_cannot_be_claimed(client):
    name = f"none_{uuid.uuid4().hex[:8]}"
    with session_scope() as db:
        db.add(User(username=name))
    assert client.post("/api/auth/login", json={"username": name, "password": PW}).status_code == 401
    assert client.post("/api/auth/signup", json={"username": name, "password": PW}).status_code == 409


def _add(client, admin, username, role, name="Ana Lee"):
    return client.post("/api/employees", headers=admin["h"], json={"name": name, "username": username, "role": role})


def _listed(client, admin, username):
    return next((p for p in client.get("/api/people", headers=admin["h"]).json() if p["username"] == username), None)


def _signup(client, username):
    return client.post("/api/auth/signup", json={"username": username, "password": PW})


def test_employee_gets_the_listed_role_at_signup(client):
    admin, username = person(client, "admin"), f"emp-{uuid.uuid4().hex[:8]}"
    assert _add(client, admin, username.upper(), "editor").status_code == 201
    assert _add(client, admin, username, "admin").status_code == 409
    before = _listed(client, admin, username)
    assert before["user_id"] is None and before["role"] == "editor"
    user = _signup(client, username).json()["user"]
    assert user["role"] == "editor" and user["display_name"] == "Ana Lee"
    assert _signup(client, f"new-{uuid.uuid4().hex[:8]}").json()["user"]["role"] == "viewer"

    # the list and the account change together, from either side
    e_url, u_url = f"/api/employees/{before['employee_id']}", f"/api/users/{user['id']}/role"
    assert client.patch(f"{e_url}/role", headers=admin["h"], json={"role": "admin"}).status_code == 204
    assert _listed(client, admin, username)["role"] == "admin"
    client.patch(u_url, headers=admin["h"], json={"role": "editor"})
    assert client.delete(e_url, headers=admin["h"]).status_code == 204
    after = _listed(client, admin, username)
    assert after["role"] == "viewer" and after["employee_id"] is None and after["user_id"] == user["id"]


def test_employee_list_is_for_admins_and_cannot_be_used_to_gain_a_role(client):
    viewer, admin, username = person(client), person(client, "admin"), f"boss-{uuid.uuid4().hex[:8]}"
    assert client.get("/api/people", headers=viewer["h"]).status_code == 403
    assert _add(client, viewer, username, "admin").status_code == 403
    assert _add(client, admin, username, "admin").status_code == 201
    # an admin cannot lower or remove themselves
    assert _add(client, admin, admin["name"], "viewer").status_code == 400
    assert _add(client, admin, admin["name"], "admin").status_code == 201
    me = _listed(client, admin, admin["name"])["employee_id"]
    assert client.patch(f"/api/employees/{me}/role", headers=admin["h"], json={"role": "viewer"}).status_code == 400
    assert client.delete(f"/api/employees/{me}", headers=admin["h"]).status_code == 400

def test_adding_someone_who_already_has_an_account(client):
    user, admin = person(client), person(client, "admin")
    assert _add(client, admin, user["name"], "editor").status_code == 201
    assert client.get("/api/users/me", headers=user["h"]).json()["role"] == "editor"


def test_closed_signup_still_lets_employees_in(client, monkeypatch):
    admin, username = person(client, "admin"), f"emp-{uuid.uuid4().hex[:8]}"
    _add(client, admin, username, "viewer")
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    assert _signup(client, "stranger").status_code == 403
    assert _signup(client, username).status_code == 201


def test_only_admins_manage_roles(client):
    viewer, admin = person(client), person(client, "admin")
    assert client.get("/api/users", headers=viewer["h"]).status_code == 403
    url = f"/api/users/{viewer['id']}/role"
    assert client.patch(url, headers=viewer["h"], json={"role": "admin"}).status_code == 403
    assert client.patch(url, headers=admin["h"], json={"role": "editor"}).json()["role"] == "editor"
    assert client.patch(f"/api/users/{admin['id']}/role", headers=admin["h"],
                        json={"role": "viewer"}).status_code == 400


def test_approve_applies_exactly_once(client):
    editor, admin, stranger = person(client, "editor"), person(client, "admin"), person(client, "editor")
    old = limit_of(1)
    c = propose(client, editor, f"UPDATE customers SET credit_limit = {old + 10} WHERE customer_id = 1")
    assert limit_of(1) == old and c["before_rows"][0]["credit_limit"] == old  # the preview changed nothing
    url = f"/api/changes/{c['id']}"
    assert client.get(url, headers=stranger["h"]).status_code == 404
    assert client.post(f"{url}/approve", headers=editor["h"], json={"revision": 1}).status_code == 403
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(
        client.post(f"{url}/approve", headers=admin["h"], json={"revision": 1}).status_code)) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200, 409, 409, 409]
    assert limit_of(1) == old + 10
    done = client.get(url, headers=editor["h"]).json()
    assert done["status"] == "applied" and [e["action"] for e in done["events"]] == ["requested", "approved",
                                                                                      "applied"]


def test_edit_needs_a_fresh_approval(client):
    editor, admin = person(client, "editor"), person(client, "admin")
    c = propose(client, editor, "UPDATE customers SET credit_limit = 111 WHERE customer_id = 2")
    url = f"/api/changes/{c['id']}"
    bad = client.put(f"{url}/sql", headers=admin["h"], json={"sql": "DELETE FROM customers", "revision": 1})
    assert bad.status_code == 422
    r = client.put(f"{url}/sql", headers=admin["h"], json={
        "sql": "UPDATE customers SET credit_limit = 222 WHERE customer_id = 2", "revision": 1}).json()
    assert r["revision"] == 2 and r["edited"] and r["after_rows"][0]["credit_limit"] == 222 and limit_of(2) != 222
    assert "You wrote the current SQL" in r["approval_blocked"]
    assert client.post(f"{url}/approve", headers=admin["h"], json={"revision": 2}).status_code == 403
    assert limit_of(2) != 222  # one admin alone cannot rewrite a request and apply it
    second = person(client, "admin")
    assert client.get(url, headers=second["h"]).json()["approval_blocked"] is None
    assert client.post(f"{url}/approve", headers=second["h"], json={"revision": 1}).status_code == 409
    assert client.post(f"{url}/approve", headers=second["h"], json={"revision": 2}).json()["status"] == "applied"
    assert limit_of(2) == 222


def test_data_changed_since_preview_is_not_overwritten(client):
    editor, admin = person(client, "editor"), person(client, "admin")
    c = propose(client, editor, "UPDATE customers SET credit_limit = 333 WHERE customer_id = 3")
    write("UPDATE supply_chain.customers SET credit_limit = 777 WHERE customer_id = 3")
    url = f"/api/changes/{c['id']}"
    r = client.post(f"{url}/approve", headers=admin["h"], json={"revision": 1})
    assert r.status_code == 409 and limit_of(3) == 777
    again = client.get(url, headers=admin["h"]).json()
    assert again["status"] == "pending" and again["revision"] == 2
    assert again["before_rows"][0]["credit_limit"] == 777


def test_lost_connection_is_not_reported_as_failed(client, monkeypatch):
    editor, admin = person(client, "editor"), person(client, "admin")
    c = propose(client, editor, "UPDATE customers SET credit_limit = 555 WHERE customer_id = 4")

    def lost(*_, **__):
        raise OperationalError("COMMIT", {}, Exception("server closed the connection"), connection_invalidated=True)

    monkeypatch.setattr(get_change_writer(), "apply", lost)
    r = client.post(f"/api/changes/{c['id']}/approve", headers=admin["h"], json={"revision": 1}).json()
    assert r["status"] == "applying" and "Check the rows" in r["error"]


def test_reject_cancel_and_self_approval(client):
    editor, admin = person(client, "editor"), person(client, "admin")
    sql = "UPDATE customers SET credit_limit = 444 WHERE customer_id = 4"
    c = propose(client, editor, sql)
    r = client.post(f"/api/changes/{c['id']}/reject", headers=admin["h"], json={"note": "too high"}).json()
    assert r["status"] == "rejected" and r["events"][-1]["note"] == "too high"
    c = propose(client, editor, sql)
    assert client.post(f"/api/changes/{c['id']}/cancel", headers=admin["h"]).status_code == 403
    assert client.post(f"/api/changes/{c['id']}/cancel", headers=editor["h"]).json()["status"] == "cancelled"
    c = propose(client, admin, sql)
    assert client.post(f"/api/changes/{c['id']}/approve", headers=admin["h"], json={"revision": 1}).status_code == 403
    assert limit_of(4) != 444


def test_insert_and_delete(client):
    editor, admin = person(client, "editor"), person(client, "admin")
    c = propose(client, editor, "INSERT INTO suppliers (supplier_id, supplier_name, country) VALUES "
                                "((SELECT MAX(supplier_id) + 1 FROM suppliers), 'Test: 100% new', 'India')")
    ok = client.post(f"/api/changes/{c['id']}/approve", headers=admin["h"], json={"revision": 1}).json()
    assert ok["status"] == "applied" and ok["after_rows"][0]["supplier_name"] == "Test: 100% new"
    new_id = ok["after_rows"][0]["supplier_id"]
    c = propose(client, editor, f"DELETE FROM suppliers WHERE supplier_id = {new_id}")
    assert c["before_rows"] and not c["after_rows"]
    assert client.post(f"/api/changes/{c['id']}/approve", headers=admin["h"],
                       json={"revision": 1}).json()["status"] == "applied"


def test_limits_and_write_role():
    with pytest.raises(Exception, match="more than 50 rows"):
        _preview(plan_change("DELETE FROM invoice_lines WHERE quantity > 0"))
    with pytest.raises(Exception, match="No rows match"):
        _preview(plan_change("DELETE FROM customers WHERE customer_id = -1"))
    with pytest.raises(Exception, match="must be owner|permission denied"):
        write("DROP TABLE supply_chain.shipments")


def test_answer_is_saved_when_the_user_leaves(client, monkeypatch):
    done = threading.Event()

    def slow_turn(*_):
        yield StreamEvent(type="session", data={})
        time.sleep(0.2)
        done.set()

    monkeypatch.setattr(chat_service, "_chat_turn", slow_turn)
    stream = chat_service.run_chat_turn(uuid.uuid4(), "q", None)
    next(stream)
    stream_reader = threading.Thread(target=lambda: next(stream, None), daemon=True)
    stream_reader.start()
    assert done.wait(3)


def test_today_is_the_last_day_with_data():
    assert get_as_of(get_settings(), get_datasource()).isoformat() == "2026-11-30"


def test_database_has_no_plain_passwords():
    with session_scope() as db:
        hashes = [h for h in db.scalars(select(User.password_hash)) if h]
    assert hashes and all(h.startswith("$argon2id$") for h in hashes)


# --------------------------------------------------------------------------- memory of past questions


def test_past_questions_are_private_and_forgotten_with_their_chat(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.db.models import ChatSession, RunMemory
    from app.llm.embeddings import EmbeddingError
    from app.services import memory

    class Embedder:
        label = "fake"

        def embed_documents(self, texts):
            return [[1.0, 0.0] if "carrier" in t.lower() else [0.0, 1.0] for t in texts]

        def embed_query(self, text):
            if text == "broken":
                raise EmbeddingError("down")
            return [1.0, 0.0] if "shipping" in text else [-1.0, -1.0]

    with session_scope() as db:
        me, other = (User(username=f"mem{uuid.uuid4().hex[:8]}") for _ in range(2))
        db.add_all([me, other])
        db.flush()
        chats = [ChatSession(user_id=u.id, title="Carriers") for u in (me, other)]
        db.add_all(chats)
        db.flush()
        old = datetime.now(UTC) - timedelta(days=40)

        def run(user, chat, question, status="success", at=old, **kw):
            r = QueryRun(user_id=user.id, session_id=chat.id, question=question, status=status,
                         answer_text=f"Answer: {question}", started_at=at, **kw)
            db.add(r)
            db.flush()
            return r.id

        first = run(me, chats[0], "Which carriers are late?")
        follow = run(me, chats[0], "only for 2025", at=old + timedelta(minutes=1))
        again = run(me, chats[0], "which carriers are late?", at=old + timedelta(minutes=2))
        run(me, chats[0], "carriers that failed", status="failed")
        run(other, chats[1], "Which carriers are late?")
        me_id, other_id, chat_id = me.id, other.id, chats[0].id

    def search(q, user=None):
        return memory.search_past(user or me_id, q, embedder=Embedder())

    assert search("what did we discuss about shipping").run_ids == [again]  # own and successful only, one per day
    assert first not in search("carriers", other_id).run_ids
    assert search("football").run_ids == []
    assert "today" in search("carriers today").message and search("carriers today").run_ids == [again]
    assert "no saved answers from yesterday" in search("what did i ask yesterday").message

    with session_scope() as db:
        assert db.get(RunMemory, first) is not None
        shown = memory.past_answers(db, me_id, [first, follow])
        assert [a.ask_again for a in shown] == ["Which carriers are late?", None]  # a bare follow-up can't be re-run
        assert memory.past_answers(db, other_id, [first]) == []

    with TestClient(app) as http:
        with session_scope() as db:
            token = auth.create_token(db.get(User, me_id))[0]
        head = {"Authorization": f"Bearer {token}"}
        monkeypatch.setattr(memory, "get_embedder", lambda: None)
        assert [s["questions"] for s in http.get("/api/sessions", headers=head).json()] == [4]
        assert http.delete(f"/api/sessions/{chat_id}", headers=head).status_code == 204
    assert search("carriers").run_ids == []
    with session_scope() as db:
        assert db.get(RunMemory, first) is None
        assert memory.past_answers(db, me_id, [first]) == []
