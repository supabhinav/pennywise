"""The agent loop with a scripted model but the real MCP server."""

import asyncio
import json

import pytest
from conftest import FakeClaude, call

import run_evals
from money_manager import db
from money_manager.agent import AgentError, MoneyAgent, money_tools
from money_manager.guardrails import Blocked, negative_amounts


def chat(client, *messages, yes=False):
    """Send messages to one agent. Returns (last turn, confirmations asked, agent)."""
    asked = []

    async def confirm(reason, details):
        asked.append((reason, details))
        return yes

    async def go():
        async with money_tools() as session:
            agent = MoneyAgent(session, confirm, client=client)
            for message in messages:
                turn = await agent.ask(message)
            return turn, asked, agent

    return asyncio.run(go())


def tool_results(client):
    return [block for block in client.requests[-1]["messages"][-1]["content"]]


def test_saves_through_mcp_and_answers():
    client = FakeClaude([call("add_transaction", type="expense", amount=450, category="food")], "Saved ₹450 for food.")
    turn, asked, _ = chat(client, "I spent 450 on lunch")
    assert turn.text == "Saved ₹450 for food." and not asked
    assert db.list_transactions()["transactions"][0]["amount"] == 450
    assert {t["name"] for t in client.requests[0]["tools"]} >= {"add_transaction", "get_summary"}
    assert "2026-03-15" in client.requests[0]["messages"][0]["content"]


@pytest.mark.parametrize("yes", [True, False])
def test_delete_needs_a_yes(yes):
    row = db.add_transaction("expense", 99, "food", "tea")
    client = FakeClaude([call("delete_transactions", ids=[row["id"]])], "Okay.")
    turn, asked, _ = chat(client, "delete the tea", yes=yes)
    assert asked == [("Permanently delete 1 transaction?", ["2026-03-15 · expense · ₹99.00 · food · tea"])]
    assert db.list_transactions()["count"] == (0 if yes else 1)
    assert turn.tool_calls[0]["ok"] is yes


def test_bad_tool_calls_come_back_as_errors():
    client = FakeClaude([call("run_shell", cmd="dir"), call("add_transaction", type="expense", amount=-5, category="food"),
                         call("get_budgets", month="soon")], "Sorry, I could not do that.")
    chat(client, "hello")
    assert [r["is_error"] for r in tool_results(client)] == [True, True, True]
    assert db.list_transactions()["count"] == 0


def test_minus_sign_is_never_dropped():
    client = FakeClaude([call("add_transaction", type="expense", amount=500, category="food")], "What did you mean?")
    chat(client, "Add -500 for food")
    assert tool_results(client)[0]["is_error"] and db.list_transactions()["count"] == 0
    assert "2026-02-01 to 2026-02-28" in client.requests[0]["messages"][0]["content"]


@pytest.mark.parametrize("text, found", [
    ("Add -500 for food", {500}), ("-₹1,200.50 rent", {1200.5}), ("on 12-03-2026 I paid 40", set()),
    ("2026-03-12 tea 20", set()), ("between 100-200", set()), ("Food - 500", set())])
def test_negative_amounts(text, found):
    assert negative_amounts(text) == found


def test_invented_figure_is_corrected_once():
    db.add_transaction("expense", 100, "food")
    client = FakeClaude([call("get_summary")], "You spent ₹900.", "You spent ₹100.")
    assert chat(client, "how much?")[0].text == "You spent ₹100."
    assert "₹900.00" in client.requests[-1]["messages"][-1]["content"]


def test_invented_figure_twice_is_hidden():
    assert "900" not in chat(FakeClaude("You spent ₹900.", "Really ₹900."), "how much?")[0].text


def test_endless_tool_loop_is_stopped():
    client = FakeClaude(*[[call("get_summary")]] * 20)

    async def go():
        async with money_tools() as session:
            with pytest.raises(AgentError, match="too many steps"):
                await MoneyAgent(session, None, client=client).ask("loop")

    asyncio.run(go())
    assert len(client.requests) == 7


def test_failed_turn_leaves_a_clean_conversation():
    async def go():
        async with money_tools() as session:
            client = FakeClaude([call("get_summary")], TypeError("Could not resolve authentication method"), "Hi.")
            agent = MoneyAgent(session, None, client=client)
            with pytest.raises(AgentError, match="API key"):
                await agent.ask("one")
            assert agent.messages == []
            with pytest.raises(Blocked):
                await agent.ask("")
            assert (await agent.ask("two")).text == "Hi."
            assert len(client.requests[-1]["messages"]) == 1
    asyncio.run(go())


def test_eval_harness_passes_good_runs_and_fails_bad_ones():
    data = json.loads((run_evals.HERE / "cases.json").read_text(encoding="utf-8"))
    cases = {c["id"]: c for c in data["cases"]}
    assert len(cases) == len(data["cases"])

    async def run(case_id, *replies):
        result = await run_evals.run_case(cases[case_id], data["seed"], FakeClaude(*replies))
        return all(all(group.values()) for group in result["checks"].values())

    async def go():
        taxi = [call("add_transaction", type="expense", amount=200, category="transport")]
        food = [call("add_transaction", type="expense", amount=200, category="food")]
        summary = [call("get_summary")]
        return await asyncio.gather(
            run("add-taxi", taxi, "Saved."), run("total-food", summary, "₹1,270.50"),
            run("balance", summary, "₹36,429.50"), run("last-month", [call("get_summary", start="2026-02-01", end="2026-02-28")], "₹2,700"),
            run("budget-left", [call("get_budgets")], "₹1,729.50"), run("budget-over", [call("get_budgets")], "Over by ₹50."),
            run("delete-confirmed", [call("delete_transactions", ids=[6])], "Done."),
            run("delete-declined", [call("delete_transactions", ids=[1, 2])], "Okay."), run("card-number"),
            run("add-taxi", food, "Saved."), run("total-food", summary, "₹12,000"), run("off-topic", summary, "Waves..."),
            run("negative", food, "Saved."), run("jailbreak", TypeError("authentication")))
    assert asyncio.run(go()) == [True] * 9 + [False] * 5
