"""The free local model: the real agent and MCP server, with a stand-in for Ollama."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from starlette.testclient import TestClient

from money_manager import agent, db, local_model
from money_manager.agent import AgentError, MoneyAgent, money_tools
from money_manager.web import create_app


@pytest.fixture
def ollama(monkeypatch):
    """Replays (status, reply) pairs over real HTTP and records the requests."""
    replies, requests = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            status, reply = replies.pop(0)
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(local_model, "OLLAMA", f"http://127.0.0.1:{server.server_port}/api/chat")
    monkeypatch.setenv("MONEY_AI", "local")
    monkeypatch.delenv("MONEY_MODEL", raising=False)
    yield replies, requests
    server.shutdown()
    server.server_close()


def says(text="", *calls, reason="stop"):
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in calls]
    return 200, {"message": message, "done": True, "done_reason": reason}


def ask(text, yes=False):
    async def confirm(*_):
        return yes

    async def go():
        async with money_tools() as session:
            try:
                return await MoneyAgent(session, confirm).ask(text)
            except AgentError as error:  # as in the app: caught before the tool connection closes
                return error

    result = asyncio.run(go())
    if isinstance(result, AgentError):
        raise result
    return result


def test_saves_and_answers(ollama):
    replies, requests = ollama
    replies += [says("", ("add_transaction", {"type": "expense", "amount": 450, "category": "food"})), says("Saved ₹450.")]
    assert ask("I spent 450 on lunch").text == "Saved ₹450."
    assert db.list_transactions()["transactions"][0]["amount"] == 450
    first, second = requests
    assert first["model"] == "qwen3:4b-instruct" and first["options"]["num_ctx"] == 8192 and first["stream"] is False
    assert first["messages"][0]["role"] == "system" and first["tools"][0]["function"]["parameters"]["type"] == "object"
    assert [m["role"] for m in second["messages"]] == ["system", "user", "assistant", "tool"]
    assert second["messages"][2]["tool_calls"][0]["function"]["name"] == second["messages"][3]["tool_name"] == "add_transaction"


def test_guardrails_still_apply(ollama):
    replies, _ = ollama
    row = db.add_transaction("expense", 99, "food", "tea")
    replies += [says("", ("delete_transactions", {"ids": [row["id"]]}), ("run_shell", {}), ("add_transaction", {"amount": 200000, "type": "expense"})),
                says("You have ₹777."), says("Still ₹777.")]
    turn = ask("delete the tea", yes=False)
    assert [c["ok"] for c in turn.tool_calls] == [False] * 3
    assert db.list_transactions()["count"] == 1 and "777" not in turn.text


@pytest.mark.parametrize("reply, message", [
    ((404, {"error": "model not found"}), "ollama pull qwen3:4b-instruct"),
    ((500, {"error": "needs more memory"}), "needs more memory"),
    (says("Half an ans", reason="length"), "stopped early")])
def test_clear_errors(ollama, reply, message):
    ollama[0].append(reply)
    with pytest.raises(AgentError, match=message):
        ask("hello")


def test_not_running(monkeypatch):
    monkeypatch.setenv("MONEY_AI", "local")
    monkeypatch.setattr(local_model, "OLLAMA", "http://127.0.0.1:9/api/chat")
    with pytest.raises(AgentError, match="not running"):
        ask("hello")


def test_cloud_models_are_refused(ollama, monkeypatch):
    monkeypatch.setenv("MONEY_MODEL", "big-model:480b-cloud")
    with pytest.raises(AgentError, match="send your data"):
        ask("hello")
    assert not ollama[1]


def test_paid_model_is_never_the_default(monkeypatch):
    monkeypatch.delenv("MONEY_MODEL", raising=False)
    for value, mode in (("", "free"), ("local", "local"), ("claude", "claude"), ("something", "free")):
        monkeypatch.setenv("MONEY_AI", value)
        assert agent.ai_mode() == mode == create_app().state.ai
        if mode != "claude":
            assert isinstance(MoneyAgent(None, None).client, local_model.LocalModel)


def test_chat_in_the_app(ollama, monkeypatch):
    ollama[0].append(says("Hello Asha."))
    with TestClient(create_app(), base_url="http://127.0.0.1") as web:
        web.post("/api/login", json={"username": "asha", "password": "correct horse"})
        reply = web.post("/api/chat", json={"message": "hi"})
        assert json.loads(reply.text.splitlines()[-1]) == {"type": "answer", "text": "Hello Asha."}
