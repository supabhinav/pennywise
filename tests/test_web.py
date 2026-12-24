"""The web API: logins, separation between users, files and chat."""

import base64
import json
import threading

import pytest
from conftest import PASSWORD, FakeClaude, call
from starlette.testclient import TestClient

from money_manager import db
from money_manager.web import create_app, routes

URL = "http://127.0.0.1"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


@pytest.fixture
def app(monkeypatch):
    monkeypatch.delenv("MONEY_USER")  # only a login may decide the user
    monkeypatch.delenv("MONEY_AI", raising=False)
    return create_app()


def enter(app, name="asha", new=False):
    client = TestClient(app, base_url=URL)
    path = "/api/register" if new else "/api/login"
    assert client.post(path, json={"username": name, "password": PASSWORD}).status_code == 200
    return client


def test_every_api_route_needs_a_login(app):
    web = TestClient(app, base_url=URL)
    open_routes = {"/api/session", "/api/register", "/api/login", "/api/recover", "/api/logout"}
    checked = 0
    for route in routes():
        path = getattr(route, "path", "")
        if path.startswith("/api/") and path not in open_routes:
            path = path.replace("{id:int}", "1").replace("{group_id:int}", "1").replace("{kind}", "csv")
            for method in route.methods - {"HEAD"}:
                kwargs = {} if method == "GET" else {"json": {}}
                assert web.request(method, path, **kwargs).status_code == 401, (method, path)
                checked += 1
    assert checked > 50


def test_users_cannot_reach_each_others_data(app):
    asha, ravi = enter(app), enter(app, "ravi", new=True)
    account = asha.post("/api/accounts", json={"name": "HDFC", "kind": "bank", "opening": 5000}).json()["id"]
    photo = asha.post("/api/receipts", json={"data": base64.b64encode(PNG).decode()}).json()["id"]
    tx = asha.post("/api/transactions", json={"type": "expense", "amount": 77, "category": "food", "note": "secret",
                                              "account_id": account, "receipt_id": photo}).json()["id"]
    pet = asha.post("/api/categories", json={"type": "expense", "name": "pets"}).json()["id"]
    bill = asha.post("/api/bills", json={"name": "Rent", "amount": 900, "category": "housing", "account_id": account}).json()["id"]
    goal = asha.post("/api/goals", json={"name": "Bike", "target": 1000}).json()["id"]
    cash = asha.get("/api/accounts").json()["accounts"][0]["id"]
    move = asha.post("/api/transfers", json={"from_id": account, "to_id": cash, "amount": 10}).json()["id"]
    group = asha.post("/api/groups", json={"name": "Goa", "members": ["Mina"]}).json()["id"]
    before = asha.get("/api/backup").json()

    for path in ("transactions", "accounts", "transfers", "categories", "budgets", "bills", "goals", "groups", "overview",
                 "backup", "insights", "report", "export/csv", "alerts"):
        reply = ravi.get(f"/api/{path}")
        assert reply.status_code == 200 and not any(w in reply.text for w in ("secret", "HDFC", "Rent", "Bike", "Goa", "pets")), path
    denied = [
        ravi.get(f"/api/receipts/{photo}"),
        ravi.put(f"/api/transactions/{tx}", json={"amount": 1}), ravi.request("DELETE", f"/api/transactions/{tx}", json={}),
        ravi.put(f"/api/accounts/{account}", json={"name": "x", "kind": "bank"}), ravi.request("DELETE", f"/api/accounts/{account}", json={}),
        ravi.put(f"/api/categories/{pet}", json={"name": "x", "icon": "x", "color": "#000000"}),
        ravi.request("DELETE", f"/api/categories/{pet}", json={}), ravi.request("DELETE", f"/api/transfers/{move}", json={}),
        ravi.put(f"/api/bills/{bill}", json={"name": "x", "amount": 1, "category": "housing"}),
        ravi.put(f"/api/goals/{goal}", json={"name": "x", "target": 1}),
        ravi.post(f"/api/bills/{bill}/pay", json={}), ravi.post(f"/api/bills/{bill}/active", json={"active": False}),
        ravi.request("DELETE", f"/api/bills/{bill}", json={}), ravi.post(f"/api/goals/{goal}/add", json={"amount": 5}),
        ravi.request("DELETE", f"/api/goals/{goal}", json={}), ravi.request("DELETE", f"/api/groups/{group}", json={}),
        ravi.post(f"/api/groups/{group}/members", json={"name": "x"}), ravi.post(f"/api/groups/{group}/leave", json={}),
        ravi.post(f"/api/groups/{group}/entries", json={"payer_id": 1, "amount": 5, "note": "x"}),
        ravi.post(f"/api/groups/{group}/settle", json={"from_id": 1, "to_id": 2, "amount": 5}),
        ravi.request("DELETE", f"/api/groups/{group}/entries/1", json={}),
        # Pointing his own records at her account, receipt or category.
        ravi.post("/api/transactions", json={"type": "expense", "amount": 1, "category": "food", "account_id": account}),
        ravi.post("/api/transactions", json={"type": "expense", "amount": 1, "category": "food", "receipt_id": photo}),
        ravi.post("/api/transactions", json={"type": "expense", "amount": 1, "category": "food", "recurring_id": bill}),
        ravi.post("/api/transactions", json={"type": "expense", "amount": 1, "category": "pets"}),
        ravi.post("/api/transfers", json={"from_id": account, "to_id": cash, "amount": 1}),
        ravi.post("/api/bills", json={"name": "x", "amount": 1, "category": "food", "account_id": account}),
        ravi.post("/api/statement/import", json={"rows": [{"date": "2026-03-01", "type": "expense", "amount": 1, "category": "food"}], "account_id": account}),
    ]
    assert [r.status_code for r in denied] == [400] * len(denied)
    assert asha.get("/api/backup").json() == before
    assert ravi.get("/api/transactions").json()["count"] == 0


def test_login_rules(app):
    web = TestClient(app, base_url=URL)
    assert web.post("/api/register", json={"username": "ASHA", "password": PASSWORD}).status_code == 400  # taken
    assert web.post("/api/register", json={"username": "new", "password": "short"}).status_code == 400
    for _ in range(5):
        assert web.post("/api/login", json={"username": "asha", "password": "wrong"}).status_code == 400
    assert web.post("/api/login", json={"username": "asha", "password": PASSWORD}).status_code == 429


def test_cookie_is_protected_and_logout_ends_the_session(app):
    web = TestClient(app, base_url=URL)
    reply = web.post("/api/login", json={"username": "asha", "password": PASSWORD})
    cookie = reply.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    token = web.cookies["pennywise"]
    assert not any(token in str(tuple(r)) for r in db.rows("SELECT * FROM sessions"))
    web.post("/api/logout", json={})
    web.cookies.set("pennywise", token)
    assert web.get("/api/overview").status_code == 401


def test_pin_lock(app):
    web = enter(app)
    assert web.post("/api/pin", json={"password": "wrong", "pin": "1234"}).status_code == 400
    assert web.post("/api/pin", json={"password": PASSWORD, "pin": "1234"}).json()["has_pin"]
    web.post("/api/lock", json={})
    assert web.get("/api/overview").status_code == 423
    assert web.post("/api/chat", json={"message": "hi"}).status_code == 423
    assert web.post("/api/unlock", json={"pin": "9999"}).status_code == 400
    assert web.post("/api/unlock", json={"pin": "1234"}).status_code == 200
    web.post("/api/lock", json={})
    for _ in range(5):
        web.post("/api/unlock", json={"pin": "0000"})
    assert web.post("/api/unlock", json={"pin": "1234"}).status_code == 401


def test_recovery_code_and_password_change(app):
    web = TestClient(app, base_url=URL)
    code = web.post("/api/register", json={"username": "mina", "password": PASSWORD}).json()["recovery_code"]
    other = enter(app, "mina")
    assert web.post("/api/password", json={"old": PASSWORD, "new": "a new password"}).status_code == 200
    assert web.get("/api/overview").status_code == 200 and other.get("/api/overview").status_code == 401
    assert web.post("/api/recover", json={"username": "mina", "code": "nope", "password": PASSWORD}).status_code == 400
    new_code = web.post("/api/recover", json={"username": "mina", "code": code.lower(), "password": PASSWORD}).json()["recovery_code"]
    assert new_code != code and web.get("/api/overview").status_code == 401
    assert web.post("/api/recover", json={"username": "mina", "code": code, "password": PASSWORD}).status_code == 400
    enter(app, "mina")


def test_delete_user_removes_everything_of_that_user_only(app):
    asha, ravi = enter(app), enter(app, "ravi", new=True)
    for web in (asha, ravi):
        web.post("/api/bills", json={"name": "Gym", "amount": 5, "category": "health", "auto": True, "next_date": "2026-03-01"})
        web.post("/api/budgets", json={"category": "food", "amount": 5})
    group = asha.post("/api/groups", json={"name": "Trip", "members": ["Mina"]}).json()["id"]
    member = asha.get("/api/groups").json()["groups"][0]["me"]
    asha.post(f"/api/groups/{group}/entries", json={"payer_id": member, "amount": 90, "note": "Taxi"})
    assert asha.post("/api/delete-user", json={"password": "wrong"}).status_code == 400
    assert asha.post("/api/delete-user", json={"password": PASSWORD}).status_code == 200
    assert asha.get("/api/overview").status_code == 401
    assert [r["user_id"] for r in db.rows("SELECT user_id FROM transactions")] == [2]
    assert not db.rows("SELECT 1 FROM groups") and not db.rows("SELECT 1 FROM shares")


def test_requests_are_checked(app):
    web = enter(app)
    post = web.post("/api/transactions", json={"type": "expense", "amount": 0, "category": "food"})
    assert post.status_code == 400 and "greater than 0" in post.json()["error"]
    for bad in ({"type": ["x"], "amount": 1, "category": "food"}, {"type": "expense", "amount": 1, "category": {"a": 1}},
                {"type": "expense", "amount": 1, "category": "food", "account_id": [1]}, {"nope": 1}, {}):
        assert web.post("/api/transactions", json=bad).status_code == 400
    assert web.post("/api/transactions", content="{}", headers={"Content-Type": "text/plain"}).status_code == 415
    assert web.post("/api/transactions", json={"note": "x" * 9_000_000}).status_code == 413
    assert web.get("/api/session", headers={"Host": "evil.example"}).status_code == 400
    assert web.post("/api/receipts", json={"data": base64.b64encode(b"<svg onload=x>").decode()}).status_code == 400
    assert "script-src 'self'" in web.get("/api/session").headers["content-security-policy"]


@pytest.mark.parametrize("kind,start", [("csv", b"\xef\xbb\xbfDate"), ("xlsx", b"PK"), ("pdf", b"%PDF")])
def test_exports(app, kind, start):
    web = enter(app)
    web.post("/api/transactions", json={"type": "expense", "amount": 99.5, "category": "food", "note": "=1+1 <b>&"})
    reply = web.get(f"/api/export/{kind}")
    assert reply.status_code == 200 and reply.content.startswith(start)
    if kind == "csv":
        assert "2026-03-15,expense,food,'=1+1 <b>&,Cash,cash,99.50" in reply.text
    if kind == "xlsx":
        import io

        from openpyxl import load_workbook
        assert load_workbook(io.BytesIO(reply.content))["Transactions"]["D2"].value == "'=1+1 <b>&"


def events(reply):
    return [json.loads(line) for line in reply.text.splitlines()]


def test_free_chat_needs_no_key_and_keeps_users_apart(app):
    asha, ravi = enter(app), enter(app, "ravi", new=True)
    said = events(asha.post("/api/chat", json={"message": "I spent 450 on lunch yesterday"}))
    assert [e["type"] for e in said] == ["tool", "answer"] and "₹450 as food" in said[-1]["text"]
    assert "₹450" in events(asha.post("/api/chat", json={"message": "how much did I spend this month?"}))[-1]["text"]
    assert "₹0" in events(ravi.post("/api/chat", json={"message": "how much did I spend this month?"}))[-1]["text"]
    assert events(asha.post("/api/chat", json={"message": "4111 1111 1111 1111"}))[0]["type"] == "error"


def test_claude_chat_with_confirmation(monkeypatch):
    row = db.add_transaction("expense", 99, "food", "tea")
    monkeypatch.delenv("MONEY_USER")
    app = create_app(FakeClaude([call("delete_transactions", ids=[row["id"]])], "Deleted."))
    ravi, replies = enter(app, "ravi", new=True), []
    with TestClient(app, base_url=URL) as web:  # one event loop for both of her requests
        web.post("/api/login", json={"username": "asha", "password": PASSWORD})
        _confirm_flow(app, web, ravi, replies)


def _confirm_flow(app, web, ravi, replies):
    thread = threading.Thread(target=lambda: replies.append(web.post("/api/chat", json={"message": "delete tea"})))
    thread.start()
    while not (1 in app.state.chats and app.state.chats[1].pending) and thread.is_alive():
        thread.join(0.02)
    key = next(iter(app.state.chats[1].pending))
    assert ravi.post("/api/chat/confirm", json={"id": key, "yes": True}).status_code == 404
    assert db.rows("SELECT COUNT(*) FROM transactions")[0][0] == 1
    assert web.post("/api/chat/confirm", json={"id": key, "yes": True}).status_code == 200
    thread.join(20)
    assert [e["type"] for e in events(replies[0])] == ["confirm", "tool", "answer"]
    assert db.rows("SELECT COUNT(*) FROM transactions")[0][0] == 0
