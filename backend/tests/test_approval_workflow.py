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


def test_old_account_sets_a_password_and_keeps_its_chats(client):
    name = f"old_{uuid.uuid4().hex[:8]}"
    with session_scope() as db:
        old = User(username=name)
        db.add(old)
        db.flush()
        db.add(chat_service.ChatSession(user_id=old.id, title="my old chat"))
    assert client.post("/api/auth/login", json={"username": name, "password": PW}).status_code == 409
    token = client.post("/api/auth/signup", json={"username": name, "password": PW}).json()["token"]
    chats = client.get("/api/sessions", headers={"Authorization": f"Bearer {token}"}).json()
    assert [c["title"] for c in chats] == ["my old chat"]
    assert client.post("/api/auth/signup", json={"username": name, "password": "takeover try"}).status_code == 409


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
