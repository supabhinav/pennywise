"""Database rules and guardrail checks."""

import pytest

from money_manager import db, guardrails as g


def test_totals_are_exact_and_period_defaults_to_this_month():
    for _ in range(3):
        db.add_transaction("expense", 0.1, "food")
    db.add_transaction("income", 100, "salary", date="2026-03-01")
    db.add_transaction("expense", 999, "food", date="2026-02-28")
    summary = db.get_summary()
    assert (summary["expense"], summary["income"], summary["balance"]) == (0.3, 100, 99.7)
    assert db.get_summary("2026-02-01", "2026-02-28")["expense"] == 999


@pytest.mark.parametrize("amount", [0, -5, "abc", None, True, float("nan"), float("inf"), 1.234, 1e12])
def test_bad_amounts_are_rejected(amount):
    with pytest.raises(ValueError):
        db.add_transaction("expense", amount, "food")
    assert db.list_transactions()["count"] == 0


@pytest.mark.parametrize("change", [
    {"type": "gift"}, {"category": "salary"}, {"category": "pets"}, {"date": "2026-03-16"},
    {"date": "15/03/2026"}, {"note": "x" * 201}])
def test_bad_fields_are_rejected(change):
    with pytest.raises(ValueError):
        db.add_transaction(**{"type": "expense", "amount": 1, "category": "food", **change})


def test_update_changes_only_given_fields():
    row = db.add_transaction("expense", 10, "food", "tea")
    assert db.update_transaction(row["id"], amount=12.5) == {**row, "amount": 12.5}


def test_delete_is_all_or_nothing():
    row = db.add_transaction("expense", 10, "food")
    with pytest.raises(ValueError):
        db.delete_transactions([row["id"], 999])
    assert db.list_transactions()["count"] == 1
    db.delete_transactions([row["id"]])
    assert db.list_transactions()["count"] == 0


def test_list_totals_cover_rows_hidden_by_the_limit():
    for amount in (5, 30, 10):
        db.add_transaction("expense", amount, "food", "50% off")
    found = db.list_transactions(search="50%", order="largest", limit=1)
    assert found["count"] == 3 and found["total_expense"] == 45
    assert [t["amount"] for t in found["transactions"]] == [30]
    assert db.list_transactions(search="5_%")["count"] == 0


def test_budget_progress_and_removal():
    db.set_budget("food", 100)
    db.add_transaction("expense", 130, "food")
    db.add_transaction("expense", 50, "food", date="2026-02-10")
    budget = db.get_budgets()["budgets"][0]
    assert (budget["spent"], budget["remaining"], budget["over_by"], budget["percent_used"]) == (130, 0, 30, 130)
    db.set_budget("food", 0)
    assert db.get_budgets()["budgets"] == []


def test_input_guardrail():
    assert g.check_input("  spent 450 on lunch ") == "spent 450 on lunch"
    for bad in ("", "   ", "x" * 1001, "card 4111 1111 1111 1111", "4111-1111-1111-1111 save"):
        with pytest.raises(g.Blocked):
            g.check_input(bad)
    g.check_input("my order number is 4111111111111112")  # fails the card checksum


def test_tool_guardrail():
    for name, args in [("run_shell", {}), ("delete_transactions", {"ids": []}), ("delete_transactions", {"ids": "all"}),
                       ("add_transaction", {"type": "expense", "amount": -1, "category": "food"}),
                       ("add_transaction", {"type": "gift", "amount": 1, "category": "food"})]:
        with pytest.raises(ValueError):
            g.check_tool_call(name, args)
    assert g.confirm_reason("delete_transactions", {"ids": [1, 2]})
    assert g.confirm_reason("add_transaction", {"amount": 100_001})
    assert g.confirm_reason("add_transaction", {"amount": 100_000}) is None
    assert g.confirm_reason("get_summary", {}) is None


def test_output_guardrail():
    text = "You spent **₹1,20,000.50**, Rs. 300, 45 rupees and ₹1.5 lakh on 3 trips (20%) since 2026."
    assert g.money_in_text(text) == {120000.5, 300, 45, 150000}
    result = {"id": 7, "count": 9, "percent_used": 42, "balance": -45.0, "rows": [{"amount": 300.0}]}
    assert g.amounts_in_result(result) == {45, 300}
    assert g.numbers_in_text("got 5k and 1,499") == {5000, 1499}
    assert g.unverified_amounts("₹300 and ₹7", {300}) == [7]
