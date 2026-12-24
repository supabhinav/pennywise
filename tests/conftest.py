from types import SimpleNamespace as Obj

import pytest

from money_manager import auth

PASSWORD = "correct horse"
auth.HASH_COST = 2  # tests create many users; real passwords use the slow default
auth._DUMMY = auth._hash("no such user")


@pytest.fixture(autouse=True)
def temp_money(tmp_path, monkeypatch):
    """Every test gets an empty database and a fixed date."""
    monkeypatch.setenv("MONEY_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("MONEY_TODAY", "2026-03-15")
    monkeypatch.setenv("MONEY_USER", str(auth.register("asha", PASSWORD, "Asha")[0]))
    auth._failures.clear()


def call(name, **args):
    return Obj(type="tool_use", id=f"call-{name}", name=name, input=args)


class FakeClaude:
    """Stands in for the API client and replays scripted replies: a string or a list of calls."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.beta = Obj(messages=Obj(create=self.create))

    async def create(self, **request):
        self.requests.append({**request, "messages": list(request["messages"])})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, str):
            return Obj(stop_reason="end_turn", content=[Obj(type="text", text=reply)])
        return Obj(stop_reason="tool_use", content=reply)
