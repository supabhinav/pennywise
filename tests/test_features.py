"""Accounts, budgets, bills, goals, groups, reports, files and the free assistant."""

import asyncio
from datetime import date, timedelta

import pytest
from conftest import PASSWORD

from money_manager import auth, db, files, groups, insights, planning
from money_manager.assistant import FreeAssistant


def spend(amount, category="food", day="2026-03-15", note="", **more):
    return db.add_transaction("expense", amount, category, note, day, **more)


def earn(amount, day="2026-03-01"):
    return db.add_transaction("income", amount, "salary", date=day)


# ---------- accounts and categories ----------

def test_balances_follow_transactions_and_transfers():
    bank = db.add_account("HDFC", "bank", opening="1000.50")["id"]
    card = db.add_account("Visa", "credit card", opening=-200, credit_limit=5000, due_day=18)["id"]
    db.add_transaction("income", 500, "salary", account_id=bank)
    spend(100, account_id=card)
    move = db.add_transfer(bank, card, 250)["id"]
    found = db.get_accounts()
    assert {a["name"]: a["balance"] for a in found["accounts"]} == {"Cash": 0, "HDFC": 1250.5, "Visa": -50}
    assert found["total_balance"] == 1200.5
    assert db.get_summary()["expense"] == 100  # moving money is not spending
    assert any("Visa bill" in a["text"] for a in planning.get_alerts())
    with pytest.raises(ValueError, match="Close it"):
        db.delete_account(card)
    db.delete_transfer(move)
    assert db.get_accounts()["total_balance"] == 1200.5
    with pytest.raises(ValueError):
        db.add_transfer(bank, bank, 5)


def test_renaming_a_category_updates_its_records():
    pets = db.add_category("expense", "Pets")["id"]
    spend(10, "pets")
    db.set_budget("pets", 100)
    db.update_category(pets, "animals", "🐶", "#1971c2")
    assert db.list_transactions(category="animals")["count"] == 1 and db.get_budgets()["budgets"][0]["category"] == "animals"
    with pytest.raises(ValueError, match="still used"):
        db.delete_category(pets)
    with pytest.raises(ValueError, match="already used"):
        db.add_category("expense", "food")


def test_foreign_currency_and_gst():
    row = db.add_transaction("expense", 10, "travel", currency="USD", rate="83.456", gst=5)
    assert (row["amount"], row["gst"], row["original"]) == (834.56, 5, "$10 at 83.456")
    for bad in ({"currency": "USD"}, {"currency": "USD", "rate": 0}, {"currency": "XYZ", "rate": 1}, {"gst": 10}, {"gst": -1}):
        with pytest.raises(ValueError):
            db.add_transaction("expense", 10, "travel", **bad)


# ---------- budgets ----------

def test_budget_periods_and_carry_forward(monkeypatch):
    db.set_budget("food", 100, carry=True)
    db.set_budget("food", 50, "week")
    db.set_budget(None, 1000, "year")
    spend(30)
    monkeypatch.setenv("MONEY_TODAY", "2026-04-10")
    spend(120, day="2026-04-10")
    month, week, year = (next(b for b in db.get_budgets()["budgets"] if b["period"] == p) for p in ("month", "week", "year"))
    assert (month["carried"], month["remaining"], month["percent_used"]) == (70, 50, 71)
    assert (week["spent"], week["over_by"], week["start"]) == (120, 70, "2026-04-06")
    assert (year["category"], year["spent"]) == ("all spending", 150)
    monkeypatch.setenv("MONEY_TODAY", "2026-05-02")
    assert next(b for b in db.get_budgets()["budgets"] if b["period"] == "month")["carried"] == 50


@pytest.mark.parametrize("spent,level", [(79, None), (80, "80"), (90, "90"), (100, "100"), (150, "100")])
def test_budget_alert_levels(spent, level):
    db.set_budget("food", 100)
    spend(spent)
    assert [a["id"].split("-")[-1] for a in planning.get_alerts()] == ([level] if level else [])


# ---------- recurring, bills, loans ----------

def test_automatic_payments_catch_up_once_and_keep_the_31st():
    planning.add_recurring("Rent", "housing", amount=100, next_date="2025-12-31", auto=True)
    planning.run_due()
    planning.run_due()
    assert [t["date"] for t in db.list_transactions()["transactions"]] == ["2026-02-28", "2026-01-31", "2025-12-31"]
    assert planning.get_bills()["bills"][0]["next_date"] == "2026-03-31"


def test_bill_status_payment_and_history():
    late = planning.add_recurring("Power", "bills", amount=50, next_date="2026-03-10")["id"]
    planning.add_recurring("Net", "bills", amount=60, next_date="2026-03-20")
    planning.add_recurring("Club", "entertainment", amount=70, next_date="2026-04-20", payments=1)
    assert [b["status"] for b in planning.get_bills()["bills"]] == ["overdue", "due soon", "upcoming"]
    assert len(planning.get_alerts()) == 2
    planning.pay_bill(late)
    bill = next(b for b in planning.get_bills()["bills"] if b["id"] == late)
    assert bill["next_date"] == "2026-04-10" and bill["history"][0]["date"] == "2026-03-15"
    planning.delete_recurring(late)
    assert db.list_transactions()["count"] == 1


def test_loan():
    made = planning.add_recurring("Car", "transport", principal=100000, rate=12, payments=12, next_date="2026-03-15")
    assert made["amount"] == 8884.88  # the standard EMI formula
    planning.pay_bill(made["id"])
    loan = planning.get_bills()["bills"][0]
    assert loan["loan_left"] == 92115.12 and loan["paid_count"] == 1
    for _ in range(11):
        planning.pay_bill(made["id"])
    loan = planning.get_bills()["bills"][0]
    assert loan["loan_left"] == 0 and loan["status"] == "finished"
    with pytest.raises(ValueError):
        planning.pay_bill(made["id"])


def test_edit_bill_keeps_history():
    bank = db.add_account("HDFC", "bank")["id"]
    id = planning.add_recurring("Rent", "housing", amount=100, next_date="2026-01-31", method="cash", payments=5)["id"]
    planning.pay_bill(id)
    find = lambda: next(b for b in planning.get_bills()["bills"] if b["id"] == id)
    assert find()["next_date"] == "2026-02-28"
    planning.update_recurring(id, "Flat rent", "bills", amount=150, next_date="2026-02-28", account_id=bank, payments=5)
    b = find()
    assert (b["name"], b["amount"], b["category"], b["account"], b["paid_count"]) == ("Flat rent", 150, "bills", "HDFC", 1)
    assert [h["amount"] for h in b["history"]] == [100]
    assert db.list_transactions()["transactions"][0]["account"] == "Cash"
    planning.pay_bill(id)
    assert find()["next_date"] == "2026-03-31"  # the 31st survives an edit that did not change the date
    assert db.list_transactions(search="Flat")["transactions"][0]["method"] == "cash"
    planning.set_recurring_active(id, False)
    planning.update_recurring(id, "Flat rent", "bills", amount=150, payments=5)
    assert (find()["status"], find()["next_date"], find()["account"]) == ("paused", "2026-03-31", "HDFC")
    for wrong in ({"amount": 0}, {"amount": 5, "payments": 1}, {"amount": 5, "principal": 100, "payments": 9},
                  {"amount": 5, "next_date": "2020-01-01"}, {"amount": 5, "account_id": 999}, {"amount": 5, "frequency": "hour"}):
        with pytest.raises(ValueError):
            planning.update_recurring(id, "x", "bills", **wrong)
    assert find()["name"] == "Flat rent"
    planning.update_recurring(id, "Flat rent", "bills", amount=150, payments=2)
    assert find()["status"] == "finished"
    planning.update_recurring(id, "Flat rent", "bills", amount=150, payments=3)
    assert find()["status"] == "upcoming"
    planning.update_recurring(id, "Flat rent", "bills", amount=150, next_date="2026-03-10", auto=True)
    assert find()["paid_count"] == 3 and find()["next_date"] == "2026-04-10"  # recorded at once, a single time


def test_edit_loan():
    id = planning.add_recurring("Car", "transport", principal=100000, rate=12, payments=12, next_date="2026-03-15")["id"]
    planning.pay_bill(id)
    planning.update_recurring(id, "Car", "transport", principal=100000, rate=10, payments=24)
    loan = planning.get_bills()["bills"][0]
    assert (loan["amount"], loan["rate"], loan["payments"], loan["paid_count"]) == (4614.49, 10, 24, 1)
    with pytest.raises(ValueError, match="interest"):
        planning.update_recurring(id, "Car", "transport", amount=10, principal=100000, rate=10, payments=24)
    with pytest.raises(ValueError, match="loan amount"):
        planning.update_recurring(id, "Car", "transport", amount=10)


def test_edit_goal():
    id = planning.add_goal("Bike", 1000, "2026-06-15")["id"]
    planning.add_to_goal(id, 400)
    planning.update_goal(id, "Scooter", 800)
    goal = planning.get_goals()["goals"][0]
    assert (goal["name"], goal["target"], goal["saved"], goal["percent"], goal["deadline"]) == ("Scooter", 800, 400, 50, None)
    with pytest.raises(ValueError):
        planning.update_goal(id, "Scooter", 0)


def test_goal():
    goal = planning.add_goal("Bike", 1000, "2026-06-15")["id"]
    planning.add_to_goal(goal, 400)
    planning.add_to_goal(goal, -100)
    found = planning.get_goals()["goals"][0]
    assert (found["saved"], found["percent"], found["monthly_needed"]) == (300, 30, 233.33)
    with pytest.raises(ValueError):
        planning.add_to_goal(goal, -301)
    planning.add_to_goal(goal, 700)
    assert "Goal reached" in planning.get_alerts()[0]["text"]


# ---------- groups ----------

def test_group_split_join_and_settle():
    group = groups.create_group("Goa", ["Ravi", "Mina"])["id"]
    found = groups.get_groups()["groups"][0]
    me, ravi, mina = (m["id"] for m in found["members"])
    groups.add_shared(group, me, 100, "Taxi")
    groups.add_shared(group, ravi, 60, "Lunch", split={str(me): 10, str(ravi): 20, str(mina): 30})
    balances = [m["balance"] for m in groups.get_groups()["groups"][0]["members"]]
    assert balances == [56.66, 6.67, -63.33] and round(sum(balances), 2) == 0
    with pytest.raises(ValueError, match="add up"):
        groups.add_shared(group, me, 100, "x", split={me: 50, ravi: 49})
    user = auth.register("ravi", PASSWORD)[0]
    with db.as_user(user):
        assert groups.get_groups() == {"groups": []}
        assert [f["name"] for f in groups.preview_group(found["code"])["free"]] == ["Ravi", "Mina"]
        groups.join_group(found["code"], ravi)
        view = groups.get_groups()["groups"][0]
        assert view["my_balance"] == 6.67
        entry = next(e for e in view["entries"] if e["note"] == "Taxi")
        with pytest.raises(ValueError, match="Only the person"):
            groups.delete_shared(group, entry["id"])
        assert db.list_transactions()["count"] == 0
    for p in groups.get_groups()["groups"][0]["settle_up"]:
        groups.settle(group, p["from_id"], p["to_id"], p["amount"])
    assert groups.get_groups()["groups"][0]["settle_up"] == []


# ---------- reports and predictions ----------

def test_reports():
    earn(1000, "2025-04-02")
    earn(500)
    spend(100, gst=18)
    spend(40, day="2026-02-10")
    month = insights.report()
    assert (month["savings_rate"], month["gst_paid"], len(month["trend"])) == (80, 18, 31)
    assert month["previous"]["expense"] == 40
    year = insights.report("financial year")
    assert (year["start"], year["end"], year["income"]) == ("2025-04-01", "2026-03-31", 1500)
    assert [t["key"] for t in year["trend"]][::11] == ["2025-04", "2026-03"]
    assert insights.report("financial year", "2026-04-01")["start"] == "2026-04-01"
    assert insights.report("week")["start"] == "2026-03-09"
    assert insights.report("custom", start="2026-03-01", end="2026-03-15")["previous"]["start"] == "2026-02-14"


def test_empty_user_has_working_pages():
    assert insights.insights()["tips"] == [] and "next_month_expense" not in insights.forecast()
    assert insights.report()["savings_rate"] is None
    assert files.export_pdf().startswith(b"%PDF") and files.export_xlsx()


def test_forecast_and_unusual():
    for month in ("2025-12", "2026-01", "2026-02"):
        earn(5000, f"{month}-01")
        for day in range(1, 29, 3):
            spend(100, day=f"{month}-{day:02d}")
    earn(5000)
    for day in range(1, 15, 3):
        spend(100, day=f"2026-03-{day:02d}")
    big = spend(2000, day="2026-03-14", note="party")
    planning.add_recurring("Rent", "housing", amount=1000, next_date="2026-03-25")
    f = insights.forecast()
    assert (f["next_month_expense"], f["next_month_income"], f["next_month_savings"]) == (1000, 5000, 4000)
    assert f["bills_due"] == 1000 and 3500 < f["month_end_expense"] < 4500  # the party is not repeated
    assert [u["id"] for u in insights.insights()["unusual"]] == [big["id"]]


def test_categories_are_suggested_and_learned():
    assert insights.suggest_category("Uber to office") == {"category": "transport", "source": "common words"}
    assert insights.suggest_category("qwerty")["category"] is None
    row = spend(5, "other", note="Sharma stores")
    assert insights.suggest_category("sharma")["category"] == "other"
    db.update_transaction(row["id"], category="groceries")  # a correction teaches it
    assert insights.suggest_category("SHARMA stores 2") == {"category": "groceries", "source": "your past records"}


# ---------- files ----------

@pytest.mark.parametrize("text,amount,day,shop", [
    ("Sharma General Store\nDate: 12/03/2026\nRice 5kg 420.00\nSub Total 462.00\nGST 5% 23.50\nTotal: 485.50\nCash 500.00", 485.5, "2026-03-12", "Sharma General Store"),
    ("TAX INVOICE\nCafe Mocha\n14-Mar-26\nGRAND TOTAL\n₹1,250.00\nThank you", 1250, "2026-03-14", "Cafe Mocha"),
    ("Medico\nA 20.00\nB 35.50", 35.5, None, "Medico"), ("", None, None, "")])
def test_receipt_reading(text, amount, day, shop):
    found = files.read_receipt(text)
    assert (found["amount"], found["date"], found["note"]) == (amount, day, shop)


def test_backup_restores_into_another_user():
    photo = files.save_receipt("iVBORw0KGgoAAAA=")["id"]
    spend(10, note="tea", receipt_id=photo)
    bank = db.add_account("HDFC", "bank")["id"]
    db.add_transfer(1, bank, 5)
    db.set_budget("food", 100)
    planning.add_recurring("Rent", "housing", amount=9, auto=True, account_id=bank)
    planning.add_to_goal(planning.add_goal("Bike", 100)["id"], 20)
    saved = files.backup()
    with db.as_user(auth.register("ravi", PASSWORD)[0]):
        spend(999)
        files.restore(saved, PASSWORD)
        again = files.backup()
        assert {k: len(v) for k, v in again["tables"].items()} == {k: len(v) for k, v in saved["tables"].items()}
        assert db.get_accounts()["total_balance"] == -19 and planning.get_goals()["goals"][0]["saved"] == 20
        assert db.list_transactions(search="tea")["transactions"][0]["receipt_id"] != photo
        broken = {**saved, "tables": {**saved["tables"], "transactions": [{**saved["tables"]["transactions"][0], "paise": "x"}]}}
        with pytest.raises(ValueError, match="Nothing was changed"):
            files.restore(broken, PASSWORD)
        assert files.backup() == again
        with pytest.raises(ValueError, match="Wrong password"):
            files.restore(saved, "nope nope")
    assert files.backup() == saved


# ---------- free assistant ----------

def ask(text, yes=False):
    async def confirm(reason, details):
        return yes

    async def on_tool(*_):
        pass

    return asyncio.run(FreeAssistant(confirm, on_tool).ask(text)).text


@pytest.mark.parametrize("text,row", [
    ("I spent 450 on lunch today", ("expense", 450, "food", "2026-03-15", "lunch")),
    ("yesterday I paid ₹1,499.50 for internet", ("expense", 1499.5, "bills", "2026-03-14", "internet")),
    ("Got 5k salary on 1 March", ("income", 5000, "salary", "2026-03-01", "")),
    ("bought shoes for 2000 on 20 Feb", ("expense", 2000, "shopping", "2026-02-20", "shoes")),
    ("uber 230", ("expense", 230, "transport", "2026-03-15", "uber"))])
def test_assistant_saves(text, row):
    ask(text)
    t = db.list_transactions()["transactions"][0]
    assert (t["type"], t["amount"], t["category"], t["date"], t["note"]) == row


@pytest.mark.parametrize("text,answer", [
    ("How much did I spend this month?", "₹1,270.50"), ("Where am I spending the most?", "1. food: ₹970.50"),
    ("How much did I spend on food last month?", "₹700"), ("Total spent in February", "₹2,700"),
    ("compare my spending with last month", "₹1,270.50"), ("how much did I spend on lunch?", "₹150"),
    ("How much of my food budget is left?", "₹29.50 left"), ("what is my balance?", "₹46,029.50"),
    ("Can I save 5,000 next month?", "Not without a change"), ("biggest expense this month?", "₹820.50"),
    ("which bills are due?", "Rent: ₹9,000"), ("How is my goal going?", "Bike"), ("what is my income?", "₹50,000"),
    ("tell me a joke", "I did not understand"), ("I bought some medicine", "How much was it?"),
    ("spent 20 on tea and 30 on bus", "one at a time"), ("delete the taxi", "last transaction"),
    ("spent -50 on tea", "greater than 0")])
def test_assistant_answers(text, answer):
    earn(50000)
    for amount, category, day, note in ((150, "food", "2026-03-10", "Lunch"), (820.5, "food", "2026-03-12", "Dinner"),
                                        (300, "transport", "2026-03-14", "Taxi"), (2000, "shopping", "2026-02-20", "Shoes"),
                                        (700, "food", "2026-02-01", "Cake")):
        spend(amount, category, day, note)
    db.set_budget("food", 1000)
    planning.add_recurring("Rent", "housing", amount=9000, next_date="2026-03-20")
    planning.add_goal("Bike", 1000)
    before = files.backup()
    assert answer in ask(text)
    assert files.backup() == before


def test_assistant_confirms_deletes_and_large_amounts():
    spend(10, note="tea")
    assert "nothing was deleted" in ask("delete my last transaction") and db.list_transactions()["count"] == 1
    assert "Deleted" in ask("delete my last transaction", yes=True) and db.list_transactions()["count"] == 0
    assert "nothing was saved" in ask("spent 2 lakh on furniture") and db.list_transactions()["count"] == 0


def test_long_history_stays_quick():
    import time
    with db.connect():
        for i in range(3000):
            spend(10 + i % 90, day=(date(2026, 3, 15) - timedelta(days=i % 700)).isoformat(), note=f"item {i % 50}")
    started = time.perf_counter()
    insights.insights()
    insights.report("year")
    assert time.perf_counter() - started < 3
