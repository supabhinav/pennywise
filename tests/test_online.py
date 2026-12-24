import json
from types import SimpleNamespace as Obj

import pytest
from conftest import PASSWORD
from starlette.testclient import TestClient

from money_manager import auth, online
from money_manager.web import create_app

HOST = "my-pc.tail1.ts.net"


@pytest.fixture
def app():
    return create_app(public=HOST, invite="AAAA-BBBB-CCCC-DDDD")


def test_sign_up_needs_the_invite_code(app):
    web = TestClient(app, base_url=f"https://{HOST}")
    assert web.get("/api/session").json()["invite"] is True
    new = {"username": "ravi", "password": PASSWORD}
    assert web.post("/api/register", json=new).status_code == 400
    # Pretending to be the local computer does not help.
    assert web.post("/api/register", json=new, headers={"host": "localhost"}).status_code == 400
    reply = web.post("/api/register", json={**new, "invite": "aaaa-bbbb-cccc-dddd "})
    assert reply.status_code == 200 and "secure" in reply.headers["set-cookie"].lower()
    assert web.get("/api/overview").status_code == 200
    for _ in range(5):
        web.post("/api/register", json={**new, "invite": "x"})
    assert web.post("/api/register", json={**new, "invite": "AAAA-BBBB-CCCC-DDDD"}).status_code == 429


def test_cookie_is_secure_even_if_the_proxy_speaks_http(app):
    web = TestClient(app, base_url=f"http://{HOST}")
    reply = web.post("/api/login", json={"username": "asha", "password": PASSWORD})
    assert reply.status_code == 200 and "secure" in reply.headers["set-cookie"].lower()


def test_other_host_names_are_refused(app):
    assert TestClient(app, base_url="https://evil.example").get("/").status_code == 400


def test_guessing_from_many_addresses_is_stopped():
    for i in range(auth.MAX_FAILURES_ANYWHERE):
        with pytest.raises(ValueError):
            auth.login("asha", "wrong", f"10.0.0.{i}")
    with pytest.raises(auth.TooMany):
        auth.login("asha", PASSWORD, "10.0.1.1")


def test_easy_passwords_are_refused():
    with pytest.raises(ValueError, match="easy to guess"):
        auth.register("ravi", "Password123")


@pytest.mark.parametrize("status, message", [
    ({"BackendState": "NeedsLogin", "Self": {"DNSName": ""}}, "sign in"), (None, "not answering"),
    ({"BackendState": "Running", "Self": {"DNSName": "My-PC.tail1.ts.net."}}, None)])
def test_tailscale_status(monkeypatch, status, message):
    monkeypatch.setattr(online.subprocess, "run", lambda *a, **k: Obj(stdout=json.dumps(status) if status else ""))
    if message:
        with pytest.raises(online.NotReady, match=message):
            online.address("tailscale")
    else:
        assert online.address("tailscale") == HOST


def test_invite_code_is_kept():
    code = online.invite_code()
    assert len(code) == 19 and online.invite_code() == code
