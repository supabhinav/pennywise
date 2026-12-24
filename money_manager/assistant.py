"""The free assistant: answers money questions with rules instead of a paid AI model.

It runs on this computer, needs no key, and only ever quotes figures from the user's records.
It has the same interface as MoneyAgent, so the web app can use either one.
"""

import re
from calendar import month_name
from datetime import date, timedelta

from . import db, files, guardrails, insights, planning, rules
from .agent import Turn

HELP = """I can help with things like:
- I spent 450 on lunch yesterday
- How much did I spend on food last month?
- Where am I spending the most?
- Compare my spending with last month
- How much of my budget is left?
- Which bills are due?
- Can I save 5,000 next month?
- Any unusual expenses?
- Delete my last transaction"""

_MONTH = "|".join(f"{m[:3].lower()}(?:{m[3:].lower()})?" for m in month_name[1:])
_DAY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH})\b|\b({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!\s*\d)", re.I)
_AMOUNT = re.compile(rf"(?:₹|\brs\.?\s*|\binr\s*)?({guardrails._NUMBER}){guardrails._UNIT}(?![\d%])", re.I)
_QUESTION = re.compile(r"\?|^(how|what|where|which|when|who|why|can|could|do|does|did|am|is|are|any|show|list|total|compare|tell|give|will|predict)\b")
_SPENT = r"\b(spent|spend|paid|pay|bought|buy|cost|expense|purchased)\b"
_EARNED = r"\b(received|recieved|got|earned|income|salary|credited|refund)\b"


def _month_day(text: str) -> tuple[str | None, str]:
    """Take a date such as "yesterday" or "14 March" out of the text."""
    today = rules.today()
    if found := files.find_date(text):
        return found, files._DATE.sub(" ", text, count=1)
    for word, back in (("day before yesterday", 2), ("yesterday", 1), ("today", 0)):
        if re.search(rf"\b{word}\b", text, re.I):
            return (today - timedelta(days=back)).isoformat(), re.sub(rf"\b{word}\b", " ", text, flags=re.I)
    if m := _DAY.search(text):
        month = files.MONTHS[(m[2] or m[3])[:3].lower()]
        for year in (today.year, today.year - 1):
            try:
                day = date(year, month, int(m[1] or m[4]))
            except ValueError:
                continue
            if day <= today:
                return day.isoformat(), text[:m.start()] + " " + text[m.end():]
    return None, text


def _span(text: str) -> tuple[str, str, str]:
    """The period a question is about, and how to say it. Default: this month."""
    today = rules.today()
    if "financial year" in text or re.search(r"\bfy\b", text):
        a, z = db.period_range("financial year", today)
        return a.isoformat(), z.isoformat(), "this financial year"
    for unit in ("week", "month", "year"):
        a, z = db.period_range(unit, today)
        if re.search(rf"\b(last|previous)\s+{unit}\b", text):
            a, z = db.period_range(unit, a - timedelta(days=1))
            return a.isoformat(), z.isoformat(), f"last {unit}"
        if re.search(rf"\bthis\s+{unit}\b", text):
            return a.isoformat(), z.isoformat(), f"this {unit}"
    if re.search(r"\b(ever|all time|so far in total|overall)\b", text):
        return "0001-01-01", today.isoformat(), "in total"
    day, _ = _month_day(text)
    if day:
        return day, day, f"on {day}" if day != today.isoformat() else "today"
    if m := re.search(rf"\b(?:in|for|during)\s+({_MONTH})\b", text):
        month = files.MONTHS[m[1][:3]]
        year = today.year if month <= today.month else today.year - 1
        return *db.month_range(f"{year}-{month:02d}"), f"in {month_name[month]} {year}"
    return *db.month_range(), "this month"


class FreeAssistant:
    def __init__(self, confirm, on_tool):
        self.confirm, self.on_tool = confirm, on_tool

    def reset(self) -> None:
        """Every message stands alone, so there is nothing to forget."""

    async def ask(self, text: str) -> Turn:
        text = guardrails.check_input(text)
        low = text.lower()
        self.money = planning._money()
        try:
            if re.search(r"\b(delete|remove|undo)\b", low):
                return await self._delete(low)
            if not _QUESTION.search(low):
                if turn := await self._add(text):
                    return turn
            return Turn(self._answer(low))
        except ValueError as error:
            return Turn(str(error))

    async def _add(self, text: str) -> Turn | None:
        low = text.lower()
        spent, earned = re.search(_SPENT, low), re.search(_EARNED, low)
        day, rest = _month_day(text)
        amounts = list(_AMOUNT.finditer(rest))
        if not amounts:
            return Turn("How much was it? For example: I spent 450 on lunch.") if spent or earned else None
        if not (spent or earned or re.search(r"\badd\b", low)):
            if len(rest.split()) > 6 or not insights.suggest_category(rest)["category"]:
                return None
        if len(amounts) > 1:
            return Turn("I saw more than one amount. Please tell me about one at a time.")
        kind = "income" if earned and not spent else "expense"
        m = amounts[0]
        if rest[:m.start()].rstrip().endswith("-"):
            return Turn("Amount must be greater than 0.")
        amount = guardrails._value(m[1], m[2])
        words = re.sub(rf"{_SPENT}|{_EARNED}|\b(i|have|add|an?|the|my|rupees?|rs|inr|on|for|from|as|of|to|at|in|me|was)\b|[₹.,!]",
                       " ", rest[:m.start()] + " " + rest[m.end():], flags=re.I)
        note = " ".join(words.split())
        guess = insights.suggest_category(f"{note} {text if kind == 'income' else ''}", kind)["category"]
        args = {"type": kind, "amount": amount, "category": guess or "other", "note": note,
                "date": day or rules.today().isoformat()}
        reason = guardrails.confirm_reason("add_transaction", args)
        if reason and not await self.confirm(reason, [f"{kind} · {args['category']} · {note or 'no note'}"]):
            return Turn("Okay, nothing was saved.")
        row = db.add_transaction(**args)
        await self.on_tool("add_transaction", args, True)
        hint = "" if guess else " I was not sure of the category; you can change it on the Transactions page."
        return Turn(f"Saved {self.money(row['amount'])} as {row['category']} {kind} on {row['date']}, "
                    f"in {row['account']}.{hint}", [{"name": "add_transaction", "args": args, "ok": True}])

    async def _delete(self, low: str) -> Turn:
        if not re.search(r"\b(last|latest|undo|recent)\b", low):
            return Turn("I can delete your last transaction. For any other, use the Transactions page.")
        found = db.rows("SELECT id FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", db.uid())
        if not found:
            return Turn("There is nothing to delete.")
        row = db.list_transactions(ids=[found[0]["id"]])["transactions"][0]
        line = f"{row['date']} · {row['type']} · {self.money(row['amount'])} · {row['category']} · {row['note']}".rstrip(" ·")
        if not await self.confirm("Permanently delete 1 transaction?", [line]):
            return Turn("Okay, nothing was deleted.")
        args = {"ids": [row["id"]]}
        db.delete_transactions(**args)
        await self.on_tool("delete_transactions", args, True)
        return Turn(f"Deleted: {line}", [{"name": "delete_transactions", "args": args, "ok": True}])

    # ---------- questions ----------

    def _answer(self, low: str) -> str:
        def has(*words):
            return any(re.search(rf"\b{w}", low) for w in words)

        if has("can i save", "could i save", "able to save"):
            return self._can_save(low)
        if has("budget"):
            return self._budgets(low)
        if has("bill", "due", "overdue", "emi", "loan", "upcoming", "subscription"):
            return self._bills()
        if has("goal"):
            return self._goals()
        if has("compare", "more than last", "less than last", "vs", "versus"):
            return self._compare(low)
        if has("predict", "forecast", "next month", "end of (the |this )?month", "will i"):
            return self._forecast()
        if has("unusual", "strange", "abnormal", "suspicious"):
            return self._unusual()
        if has("reduce", "cut", "tips?", "advice", "save more", "unnecessary", "insight", "pattern"):
            tips = insights.insights()["tips"]
            return "\n".join(f"- {t}" for t in tips) or "I see nothing that stands out. Keep recording and I will find patterns."
        if has("balance", "account", "how much (money )?do i have", "wallet", "bank"):
            found = db.get_accounts()
            lines = [f"- {a['name']}: {self.money(a['balance'])}" for a in found["accounts"] if not a["archived"]]
            return f"Your total balance is {self.money(found['total_balance'])}.\n" + "\n".join(lines)
        if has("biggest", "largest", "most expensive"):
            return self._biggest(low)
        if has("where", "most", "top", "highest", "categor"):
            return self._top(low)
        if has("spen", "spent", "expense", "paid", "cost", "earn", "income", "receive", "saved?", "saving", "left", "total", "summary"):
            return self._total(low)
        return "I did not understand that. " + HELP if not has("help", "hi\\b", "hello") else HELP

    def _category(self, low: str) -> tuple[str, str] | None:
        """A category the question names, in its own words or by a common word such as "taxi"."""
        for kind, items in db.get_categories().items():
            for c in items:
                if c["name"] != "other" and re.search(rf"\b{re.escape(c['name'])}\b", low):
                    return kind, c["name"]
        return None

    def _total(self, low: str) -> str:
        start, end, when = _span(low)
        named = self._category(low)
        if named:
            kind, category = named
            found = db.list_transactions(start, end, kind, category, limit=1)
            verb = "spent" if kind == "expense" else "received"
            return (f"You {verb} {self.money(found[f'total_{kind}'])} on {category} {when}, in {found['count']} "
                    f"transaction{'s' if found['count'] != 1 else ''}.")
        if m := re.search(r"\bon\s+([a-z][a-z ]+?)(?:\s+(?:this|last|in|today|yesterday|so far|ever)\b|\s*\?|$)", low):
            found = db.list_transactions(start, end, "expense", search=m[1], limit=1)
            return (f"I found {found['count']} expense{'s' if found['count'] != 1 else ''} with \u201c{m[1]}\u201d in the "
                    f"description {when}: {self.money(found['total_expense'])}.")
        s = db.get_summary(start, end)
        if re.search(r"\b(earn|income|receive)", low):
            return f"Your income {when} was {self.money(s['income'])}."
        if re.search(r"\b(save|left|saving|summary|balance)", low):
            return (f"{when.capitalize()}: income {self.money(s['income'])}, expenses {self.money(s['expense'])}, "
                    f"{'left over' if s['balance'] >= 0 else 'short by'} {self.money(abs(s['balance']))}.")
        return f"You spent {self.money(s['expense'])} {when}."

    def _top(self, low: str) -> str:
        start, end, when = _span(low)
        s = db.get_summary(start, end)
        if not s["expense"]:
            return f"There are no expenses {when}."
        lines = [f"{i}. {c}: {self.money(a)} ({100 * a / s['expense']:.0f}%)"
                 for i, (c, a) in enumerate(list(s["expense_by_category"].items())[:5], 1)]
        return f"Your biggest spending categories {when}:\n" + "\n".join(lines)

    def _biggest(self, low: str) -> str:
        start, end, when = _span(low)
        named = self._category(low)
        found = db.list_transactions(start, end, "expense", named[1] if named and named[0] == "expense" else None,
                                     order="largest", limit=3)["transactions"]
        if not found:
            return f"There are no expenses {when}."
        return f"Your largest expenses {when}:\n" + "\n".join(
            f"{i}. {self.money(t['amount'])} · {t['note'] or t['category']} · {t['date']}" for i, t in enumerate(found, 1))

    def _compare(self, low: str) -> str:
        unit = "week" if "week" in low else "year" if "year" in low else "month"
        today = rules.today()
        start, _ = db.period_range(unit, today)
        before, before_end = db.period_range(unit, start - timedelta(days=1))
        same = min(before + (today - start), before_end)  # compare equal parts, not a part with a whole
        now = db.get_summary(start.isoformat(), today.isoformat())
        old = db.get_summary(before.isoformat(), same.isoformat())
        gap = round(now["expense"] - old["expense"], 2)
        text = (f"This {unit} so far you spent {self.money(now['expense'])}. By the same day last {unit} it was "
                f"{self.money(old['expense'])}, so you are ")
        text += f"{self.money(abs(gap))} {'higher' if gap > 0 else 'lower'}." if gap else "exactly level."
        names = set(now["expense_by_category"]) | set(old["expense_by_category"])
        change = {n: round(now["expense_by_category"].get(n, 0) - old["expense_by_category"].get(n, 0), 2) for n in names}
        top = sorted((n for n in names if change[n]), key=lambda n: -abs(change[n]))[:3]
        return text + "".join(f"\n- {n}: {'up' if change[n] > 0 else 'down'} {self.money(abs(change[n]))}" for n in top)

    def _budgets(self, low: str) -> str:
        found = db.get_budgets()["budgets"]
        named = self._category(low)
        if named:
            found = [b for b in found if b["category"] == named[1]]
        if not found:
            return f"You have no {named[1] + ' ' if named else ''}budget yet. You can set one on the Budgets page."
        return "\n".join(
            f"- {b['category']} ({b['period']}): "
            + (f"over by {self.money(b['over_by'])}" if b["over_by"] else f"{self.money(b['remaining'])} left")
            + f", spent {self.money(b['spent'])}" for b in found)

    def _bills(self) -> str:
        found = [b for b in planning.get_bills()["bills"] if b["status"] in ("overdue", "due soon", "upcoming")]
        if not found:
            return "You have no upcoming bills. You can add them on the Bills page."
        return "\n".join(f"- {b['name']}: {self.money(b['amount'])}, {b['status']}, {b['next_date']}"
                         + (f", {self.money(b['loan_left'])} of the loan left" if "loan_left" in b else "") for b in found[:10])

    def _goals(self) -> str:
        found = planning.get_goals()["goals"]
        return "\n".join(f"- {g['name']}: {self.money(g['saved'])} of {self.money(g['target'])} ({g['percent']}%)"
                         for g in found) or "You have no savings goals yet. You can add one on the Goals page."

    def _forecast(self) -> str:
        f = insights.forecast()
        text = f"At this pace you will have spent about {self.money(f['month_end_expense'])} by the end of this month."
        if "next_month_expense" not in f:
            return text + " I need one full month of records to predict next month."
        return text + (f" Next month looks like about {self.money(f['next_month_expense'])} of expenses and "
                       f"{self.money(f['next_month_income'])} of income, based on your last {f['months_used']} "
                       f"month{'s' if f['months_used'] > 1 else ''}.")

    def _unusual(self) -> str:
        found = insights.insights()["unusual"]
        return "\n".join(f"- {self.money(u['amount'])} on {u['note'] or u['category']} ({u['date']}); your usual "
                         f"{u['category']} expense is {self.money(u['usual'])}" for u in found[:5]
                         ) or "I found nothing unusual in the last 45 days."

    def _can_save(self, low: str) -> str:
        m = _AMOUNT.search(low)
        f = insights.forecast()
        if "next_month_savings" not in f:
            return "I need at least one full month of records to answer that."
        likely, base = f["next_month_savings"], f"Based on your last {f['months_used']} month{'s' if f['months_used'] > 1 else ''}, "
        if likely <= 0:
            base += f"you are likely to be {self.money(-likely)} short next month." if likely else "you are likely to break even next month."
        else:
            base += f"you are likely to have about {self.money(likely)} left over next month."
        if not m:
            return base
        want = guardrails._value(m[1], m[2])
        if likely >= want:
            return f"Yes, probably. {base}"
        top = next(iter(db.get_summary(*map(str, db.period_range("month", db.period_range(
            "month", rules.today())[0] - timedelta(days=1))))["expense_by_category"].items()), None)
        cut = f" Your biggest category last month was {top[0]} at {self.money(top[1])}, so start there." if top else ""
        return f"Not without a change. {base} You would need to cut about {self.money(want - likely)}.{cut}"
