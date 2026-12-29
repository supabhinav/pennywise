"""The notebook: notes written like a paper notebook, one item per line, such as "Milk 60".

A note is either an expense log, whose lines can be saved as transactions after a review, or a
budget plan, whose lines are compared with this month's spending and can become monthly budgets.
Nothing in a note counts as a transaction or a budget until the person chooses to save it.
"""

import re
from datetime import date, datetime

from . import db, insights, rules, statements
from .db import owned, rows, run, uid

KINDS = ("log", "plan")
MAX_NOTES = 200
MAX_BODY = 20_000
MAX_LINES = 500

# The last number on a line is its amount: "Milk 60", "Rent - 12,000", "Swiggy Rs. 1.2k", "Salary +50000".
_AMOUNT = re.compile(
    r"(?<![\w.])(?P<sign>[+-]?)\s*(?:rs\.?|inr|\u20b9)?\s*(?P<num>\d{1,3}(?:,\d{2,3})+|\d+)(?P<dec>\.\d{1,2})?"
    r"\s*(?P<unit>k|lakhs?|lacs?)?(?![\w.])", re.I)
_UNITS = {"k": 1000, "lac": 100_000, "lacs": 100_000, "lakh": 100_000, "lakhs": 100_000}
_BULLET = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s+")
_INCOME = re.compile(r"\b(salary|income|received|got|refund|cashback|bonus|interest)\b", re.I)


def _amount(match) -> int | None:
    """Paise for one amount, or None if it is out of range."""
    text = match["num"].replace(",", "") + (match["dec"] or "")
    try:
        paise = rules.to_paise(text)
    except ValueError:
        return None
    unit = (match["unit"] or "").lower()
    paise *= _UNITS.get(unit, 1)
    return paise if paise <= rules.MAX_AMOUNT * 100 else None


def _category(label: str, kind: str, names: dict[str, list[str]]) -> str | None:
    """A category named in the label first, then the user's usual choice for words like it."""
    words = set(re.findall(r"[^\W\d_]{2,}", label.lower()))
    for name in names[kind]:
        if name != "other" and set(re.findall(r"[^\W\d_]{2,}", name.lower())) <= words:
            return name
    return insights.suggest_category(label, kind)["category"]


def read_lines(body: str, kind: str) -> dict:
    """Every line with an amount, and the totals. Lines starting with # are headings."""
    names = {k: [c["name"] for c in v] for k, v in db.get_categories().items()}
    lines, totals = [], {"expense": 0, "income": 0}
    for number, raw in enumerate(body.splitlines(), 1):
        text = _BULLET.sub("", raw).strip()
        if not text or text.startswith("#"):
            continue
        found = list(_AMOUNT.finditer(text))
        if not found:
            continue
        match = found[-1]
        paise = _amount(match)
        if paise is None:
            continue
        label = " ".join((text[:match.start()] + " " + text[match.end():]).replace(":", " ").replace("=", " ")
                         .strip(" -").split())
        income = kind == "log" and (match["sign"] == "+" or bool(_INCOME.search(label)))
        type_ = "income" if income else "expense"
        lines.append({"line": number, "text": text[:rules.MAX_NOTE], "label": label[:rules.MAX_NOTE] or "Item",
                      "type": type_, "amount": paise / 100,
                      "category": _category(label, type_, names) if label else None})
        totals[type_] += paise
    return {"lines": lines, "expense": totals["expense"] / 100, "income": totals["income"] / 100,
            "net": (totals["income"] - totals["expense"]) / 100}


def _plan_status(lines: list[dict]) -> dict:
    """Planned against spent this month, per category the plan names."""
    first, last = (date.fromisoformat(d) for d in db.month_range())
    planned: dict[str, int] = {}
    for item in lines:
        if item["category"]:
            planned[item["category"]] = planned.get(item["category"], 0) + round(item["amount"] * 100)
    budgets = {r["category"]: r["paise"] for r in rows(
        "SELECT category, paise FROM budgets WHERE user_id = ? AND period = 'month' AND category IS NOT NULL", uid())}
    result = []
    for category, paise in planned.items():
        spent = db._spent(category, first, last)
        result.append({"category": category, "planned": paise / 100, "spent": spent / 100,
                       "left": (paise - spent) / 100, "percent": int(100 * spent / paise),
                       "budget": db.rupees(budgets.get(category))})
    return {"month": first.strftime("%Y-%m"), "categories": result,
            "unmatched": [i["label"] for i in lines if not i["category"]]}


def _note(r) -> dict:
    parsed = read_lines(r["body"], r["kind"])
    note = {"id": r["id"], "title": r["title"], "kind": r["kind"], "body": r["body"], "updated": r["updated"], **parsed}
    if r["kind"] == "plan":
        note["plan"] = _plan_status(parsed["lines"])
    return note


def _clean(title, kind, body) -> tuple[str, str, str]:
    rules.clean_choice("Kind", kind, KINDS)
    body = str(body or "").replace("\r\n", "\n")
    if len(body) > MAX_BODY:
        raise ValueError(f"A note can hold at most {MAX_BODY:,} characters.")
    if body.count("\n") >= MAX_LINES:
        raise ValueError(f"A note can hold at most {MAX_LINES} lines.")
    return rules.clean_name(title, "Title", 60), kind, body


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def get_notes() -> dict:
    with db.connect():
        return {"notes": [_note(r) for r in rows("SELECT * FROM notes WHERE user_id = ? ORDER BY updated DESC, id DESC",
                                                 uid())]}


def get_note(id) -> dict:
    with db.connect():
        return _note(owned("notes", id))


def add_note(title, kind="log", body="") -> dict:
    title, kind, body = _clean(title, kind, body)
    with db.connect():
        if rows("SELECT COUNT(*) FROM notes WHERE user_id = ?", uid())[0][0] >= MAX_NOTES:
            raise ValueError(f"You can keep at most {MAX_NOTES} notes. Delete some first.")
        return {"id": run("INSERT INTO notes (user_id, title, kind, body, updated) VALUES (?,?,?,?,?)",
                          uid(), title, kind, body, _now())}


def update_note(id, title, kind, body) -> dict:
    title, kind, body = _clean(title, kind, body)
    with db.connect():
        owned("notes", id)
        run("UPDATE notes SET title = ?, kind = ?, body = ?, updated = ? WHERE id = ?", title, kind, body, _now(), id)
    return {"id": id}


def delete_note(id) -> dict:
    with db.connect():
        owned("notes", id)
        run("DELETE FROM notes WHERE id = ?", id)
    return {"id": id}


def note_rows(id, date=None) -> dict:
    """An expense log's lines as rows to review, the same way as a bank statement. Nothing is saved."""
    day = rules.clean_date(date or rules.today().isoformat())
    with db.connect():
        note = owned("notes", id)
        if note["kind"] != "log":
            raise ValueError("Only an expense log can be saved as transactions.")
        lines = read_lines(note["body"], "log")["lines"]
        if not lines:
            raise ValueError("No line in this note has an amount, such as Milk 60.")
        return statements._review([{"date": day, "type": i["type"], "amount": i["amount"], "note": i["label"],
                                    "method": "cash"} for i in lines])


def apply_plan(id) -> dict:
    """Make each category in a budget plan a monthly budget of the planned amount."""
    with db.connect():
        note = owned("notes", id)
        if note["kind"] != "plan":
            raise ValueError("Only a budget plan can become budgets.")
        status = _plan_status(read_lines(note["body"], "plan")["lines"])
        if not status["categories"]:
            raise ValueError("No line names a category. Start a line with one, such as Food 6000.")
        for item in status["categories"]:
            db.set_budget(item["category"], item["planned"], "month")
    return {"budgets": len(status["categories"]), "skipped": status["unmatched"]}
