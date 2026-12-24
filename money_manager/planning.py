"""Recurring payments, bills, EMIs, savings goals and alerts."""

from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from . import db, rules
from .db import owned, rows, run, rupees, uid

FREQUENCIES = ("day", "week", "month", "year")
REMIND_DAYS = 5
MAX_CATCH_UP = 400  # automatic records created in one go after a long break


# ---------- recurring payments ----------

def _step(day: date, frequency: str, anchor: int) -> date:
    """The next due date. The anchor keeps a payment on the 31st after a short month."""
    if frequency in ("day", "week"):
        return day + timedelta(days=1 if frequency == "day" else 7)
    months = day.year * 12 + day.month - 1 + (1 if frequency == "month" else 12)
    year, month = divmod(months, 12)
    return date(year, month + 1, min(anchor, monthrange(year, month + 1)[1]))


def emi(principal: int, rate: Decimal, payments: int) -> int:
    """Monthly instalment in paise for a yearly interest rate in percent."""
    r = rate / 1200
    if r == 0:
        return max(1, round(Decimal(principal) / payments))
    growth = (1 + r) ** payments
    return round(principal * r * growth / (growth - 1))


def _loan_left(row) -> int:
    """Principal still owed after the payments made so far."""
    if row["payments"] is not None and row["paid"] >= row["payments"]:
        return 0
    r, left = Decimal(row["rate"]) / 1200, Decimal(row["principal"])
    for _ in range(row["paid"]):
        left = left * (1 + r) - row["paise"]
    return max(0, round(left))


def _first_date(value) -> date:
    first = date.fromisoformat(rules.clean_date(value or rules.today().isoformat(), allow_future=True))
    if first < rules.today() - timedelta(days=366):
        raise ValueError("The first date must be within the last year.")
    return first


def _terms(amount, frequency, payments, principal, rate) -> tuple:
    """Checked (paise, payments, principal, rate) of a bill, or of a loan when there is a principal."""
    rules.clean_choice("Frequency", frequency, FREQUENCIES)
    payments = rules.clean_int(payments, "Number of payments", 1, 600) if payments else None
    if not principal:
        return rules.to_paise(amount), payments, None, None
    principal = rules.to_paise(principal)
    try:
        rate = Decimal(str(rate or 0))
    except InvalidOperation:
        raise ValueError("Interest rate must be a number.") from None
    if not rate.is_finite() or not 0 <= rate <= 100:
        raise ValueError("Interest rate must be from 0 to 100.")
    if not payments or frequency != "month":
        raise ValueError("A loan needs a number of monthly payments.")
    paise = rules.to_paise(amount) if amount else emi(principal, rate, payments)
    if paise <= principal * rate / 1200:
        raise ValueError("That EMI does not cover the interest.")
    return paise, payments, principal, str(rate)


def add_recurring(name, category, type="expense", amount=None, frequency="month", next_date=None, account_id=None,
                  method="upi", auto=False, payments=None, principal=None, rate=None) -> dict:
    """A repeating payment. `auto` records it on its date; otherwise it is a bill to mark as paid.

    With `principal`, `rate` and `payments` it is a loan, and the EMI is worked out if not given.
    """
    first = _first_date(next_date)
    paise, payments, principal, rate = _terms(amount, frequency, payments, principal, rate)
    with db.connect():
        new_id = run(
            """INSERT INTO recurring (user_id, name, type, paise, category, account_id, method, frequency,
                                      next_date, day, auto, payments, principal, rate)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            uid(), rules.clean_name(name), rules.clean_type(type), paise, db.clean_category(type, category),
            db._account(account_id), rules.clean_choice("Payment method", method, rules.METHODS), frequency,
            first.isoformat(), first.day, bool(auto), payments, principal, rate)
        run_due()
    return {"id": new_id, "amount": rupees(paise)}


def update_recurring(id, name, category, amount=None, frequency="month", next_date=None, account_id=None,
                     method=None, auto=False, payments=None, principal=None, rate=None) -> dict:
    """Change what happens from now on. Payments already recorded stay as they are.

    Without `next_date`, `account_id` or `method`, that part is kept.
    """
    with db.connect():
        row = owned("recurring", id)
        if bool(principal) != bool(row["principal"]):
            raise ValueError("A loan needs its loan amount." if row["principal"] else "A bill cannot become a loan. Add the loan instead.")
        paise, payments, principal, rate = _terms(amount, frequency, payments, principal, rate)
        if payments is not None and payments < row["paid"]:
            raise ValueError(f"{row['paid']} payments are already made, so the total cannot be lower.")
        due, day = row["next_date"], row["day"]
        if next_date and next_date != due:  # an unchanged date keeps its anchor, such as the 31st
            first = _first_date(next_date)
            due, day = first.isoformat(), first.day
        was_finished = row["payments"] is not None and row["paid"] >= row["payments"]
        finished = payments is not None and row["paid"] >= payments
        same_account = account_id is None or str(account_id) == str(row["account_id"])
        run("""UPDATE recurring SET name=?, paise=?, category=?, account_id=?, method=?, frequency=?, next_date=?, day=?,
                                    auto=?, payments=?, principal=?, rate=?, active=? WHERE id=?""",
            rules.clean_name(name), paise, db.clean_category(row["type"], category),
            row["account_id"] if same_account else db._account(account_id),
            rules.clean_choice("Payment method", method or row["method"], rules.METHODS), frequency, due, day, bool(auto),
            payments, principal, rate, not finished and (was_finished or bool(row["active"])), id)
        run_due()
    return {"id": id, "amount": rupees(paise)}


def _record(row, day: str) -> None:
    """Save one payment and move to the next due date."""
    db.add_transaction(row["type"], Decimal(row["paise"]) / 100, row["category"], row["name"], day,
                       row["account_id"], row["method"], recurring_id=row["id"])
    paid = row["paid"] + 1
    following = _step(date.fromisoformat(row["next_date"]), row["frequency"], row["day"])
    run("UPDATE recurring SET paid = ?, next_date = ?, active = ? WHERE id = ?",
        paid, following.isoformat(), row["payments"] is None or paid < row["payments"], row["id"])


def run_due() -> int:
    """Create the automatic records that have become due. Safe to call at any time."""
    today, made = rules.today().isoformat(), 0
    with db.connect():
        while made < MAX_CATCH_UP:
            due = rows("SELECT * FROM recurring WHERE user_id = ? AND auto AND active AND next_date <= ?", uid(), today)
            if not due:
                break
            for row in due:
                if rows("SELECT archived FROM accounts WHERE id = ?", row["account_id"])[0]["archived"]:
                    run("UPDATE recurring SET active = 0 WHERE id = ?", row["id"])  # its account was closed
                else:
                    _record(row, row["next_date"])
                    made += 1
    return made


def pay_bill(id, date=None) -> dict:
    """Record a payment for a bill, dated today unless told otherwise."""
    with db.connect():
        row = owned("recurring", id)
        if not row["active"]:
            raise ValueError("This one is paused or finished.")
        _record(row, date or rules.today().isoformat())
    return {"id": id}


def set_recurring_active(id, active) -> dict:
    with db.connect():
        row = owned("recurring", id)
        if active and row["payments"] is not None and row["paid"] >= row["payments"]:
            raise ValueError("All payments are done.")
        following = date.fromisoformat(row["next_date"])
        while active and row["auto"] and following < rules.today():  # do not back-fill the paused time
            following = _step(following, row["frequency"], row["day"])
        run("UPDATE recurring SET active = ?, next_date = ? WHERE id = ?", bool(active), following.isoformat(), id)
    return {"id": id}


def delete_recurring(id) -> dict:
    """Stop it for good. Payments already recorded stay in the history."""
    with db.connect():
        owned("recurring", id)
        run("UPDATE transactions SET recurring_id = NULL WHERE recurring_id = ?", id)
        run("DELETE FROM recurring WHERE id = ?", id)
    return {"id": id}


def get_bills() -> dict:
    """Recurring payments with due dates, loan balances and recent payments."""
    today, result = rules.today(), []
    with db.connect():
        for r in rows("""SELECT r.*, a.name AS account FROM recurring r JOIN accounts a ON a.id = r.account_id
                         WHERE r.user_id = ? ORDER BY r.active DESC, r.next_date""", uid()):
            days = (date.fromisoformat(r["next_date"]) - today).days
            finished = r["payments"] is not None and r["paid"] >= r["payments"]
            item = {
                "id": r["id"], "name": r["name"], "type": r["type"], "amount": rupees(r["paise"]),
                "category": r["category"], "account": r["account"], "account_id": r["account_id"], "frequency": r["frequency"],
                "next_date": r["next_date"], "auto": bool(r["auto"]),
                "status": "finished" if finished else "paused" if not r["active"] else "overdue" if days < 0
                else "due soon" if days <= REMIND_DAYS else "upcoming",
                "paid_count": r["paid"], "payments": r["payments"],
                "history": [{"id": t["id"], "date": t["date"], "amount": rupees(t["paise"])} for t in rows(
                    "SELECT id, date, paise FROM transactions WHERE recurring_id = ? ORDER BY date DESC LIMIT 12", r["id"])]}
            if r["principal"]:
                item |= {"principal": rupees(r["principal"]), "rate": float(r["rate"]),
                         "loan_left": rupees(_loan_left(r)),
                         "total_interest": max(0, r["paise"] * r["payments"] - r["principal"]) / 100}
            result.append(item)
    return {"bills": result}


def due_before(end: date) -> dict[str, int]:
    """Paise still expected by `end` from active recurring payments, by type."""
    totals = dict.fromkeys(rules.TYPES, 0)
    for r in rows("SELECT * FROM recurring WHERE user_id = ? AND active", uid()):
        day, left = date.fromisoformat(r["next_date"]), 400 if r["payments"] is None else r["payments"] - r["paid"]
        while day <= end and left > 0:
            totals[r["type"]] += r["paise"]
            day, left = _step(day, r["frequency"], r["day"]), left - 1
    return totals


# ---------- savings goals ----------

def add_goal(name, target, deadline=None) -> dict:
    deadline = rules.clean_date(deadline, allow_future=True) if deadline else None
    return {"id": run("INSERT INTO goals (user_id, name, target, deadline) VALUES (?,?,?,?)",
                      uid(), rules.clean_name(name), rules.to_paise(target), deadline)}


def update_goal(id, name, target, deadline=None) -> dict:
    """Change the plan. Money already saved for the goal stays."""
    deadline = rules.clean_date(deadline, allow_future=True) if deadline else None
    with db.connect():
        owned("goals", id)
        run("UPDATE goals SET name = ?, target = ?, deadline = ? WHERE id = ?",
            rules.clean_name(name), rules.to_paise(target), deadline, id)
    return {"id": id}


def add_to_goal(id, amount) -> dict:
    """Put money towards a goal, or take it back with a negative amount."""
    paise = rules.signed_paise(amount)
    if not paise:
        raise ValueError("Amount must not be 0.")
    with db.connect():
        owned("goals", id)
        saved = rows("SELECT COALESCE(SUM(paise), 0) FROM goal_entries WHERE goal_id = ?", id)[0][0]
        if saved + paise < 0:
            raise ValueError("That is more than you have saved for this goal.")
        run("INSERT INTO goal_entries (goal_id, paise, date) VALUES (?,?,?)", id, paise, rules.today().isoformat())
    return {"id": id}


def delete_goal(id) -> dict:
    with db.connect():
        owned("goals", id)
        run("DELETE FROM goals WHERE id = ?", id)
    return {"id": id}


def get_goals() -> dict:
    today, result = rules.today(), []
    for g in rows("""SELECT g.*, (SELECT COALESCE(SUM(paise), 0) FROM goal_entries WHERE goal_id = g.id) AS saved
                     FROM goals g WHERE user_id = ? ORDER BY id""", uid()):
        left = max(0, g["target"] - g["saved"])
        item = {"id": g["id"], "name": g["name"], "target": rupees(g["target"]), "saved": rupees(g["saved"]),
                "remaining": rupees(left), "deadline": g["deadline"], "done": not left,
                "percent": min(100, int(100 * g["saved"] / g["target"]))}
        if g["deadline"] and left:
            end = date.fromisoformat(g["deadline"])
            months = max(1, (end.year - today.year) * 12 + end.month - today.month)
            item |= {"late": end < today, "monthly_needed": round(left / months) / 100}
        result.append(item)
    return {"goals": result}


# ---------- alerts ----------

def get_alerts() -> list[dict]:
    """Things that need attention now. The id stays the same until the situation changes."""
    money = _money()
    alerts = []
    for b in db.get_budgets()["budgets"]:
        level = next((limit for limit in (100, 90, 80) if b["percent_used"] >= limit), None)
        if level:
            text = (f"over by {money(b['over_by'])}" if b["over_by"]
                    else f"{b['percent_used']}% used, {money(b['remaining'])} left")
            alerts.append({"id": f"budget-{b['id']}-{b['start']}-{level}", "page": "budgets",
                           "level": "critical" if level == 100 else "warning",
                           "text": f"{'Total' if b['category'] == 'all spending' else b['category'].capitalize()} budget this {b['period']}: {text}"})
    for r in get_bills()["bills"]:
        if r["status"] in ("overdue", "due soon") and not r["auto"] and r["type"] == "expense":
            word = "was due on" if r["status"] == "overdue" else "is due on"
            alerts.append({"id": f"bill-{r['id']}-{r['next_date']}-{r['status']}", "page": "bills",
                           "level": "critical" if r["status"] == "overdue" else "warning",
                           "text": f"{r['name']} ({money(r['amount'])}) {word} {r['next_date']}"})
    for a in db.get_accounts()["accounts"]:
        if a["due_day"] and a["balance"] < 0 and not a["archived"]:
            due = _next_day(a["due_day"])
            if (due - rules.today()).days <= REMIND_DAYS:
                alerts.append({"id": f"card-{a['id']}-{due}", "page": "accounts", "level": "warning",
                               "text": f"{a['name']} bill: {money(-a['balance'])} owed, due on {due}"})
    for g in get_goals()["goals"]:
        if g["done"]:
            alerts.append({"id": f"goal-{g['id']}-done", "page": "goals", "level": "good",
                           "text": f"Goal reached: {g['name']}"})
    return alerts


def _next_day(day: int) -> date:
    today = rules.today()
    this = today.replace(day=min(day, monthrange(today.year, today.month)[1]))
    return this if this >= today else _step(this, "month", day)


def _money():
    currency = rows("SELECT currency FROM users WHERE id = ?", uid())[0]["currency"]
    return lambda amount: rules.money(amount, currency)
