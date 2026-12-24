"""Reports, predictions, unusual spending and automatic categories.

Plain statistics on the user's own records: free, private, and each result can be explained.
"""

import math
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median

from . import db, planning, rules
from .db import rows, rupees, uid

# ---------- reports ----------


def report(period="month", day=None, start=None, end=None) -> dict:
    """Everything about one period, compared with the period of the same kind before it."""
    if period == "custom":
        first, last = map(date.fromisoformat, db._period(start, end))
        before = (first - (last - first) - timedelta(days=1), first - timedelta(days=1)) if start else (first, first)
    else:
        day = date.fromisoformat(rules.clean_date(day or rules.today().isoformat(), allow_future=True))
        first, last = db.period_range(period, day)
        before = db.period_range(period, first - timedelta(days=1))
    a, z = first.isoformat(), last.isoformat()
    by_month = (last - first).days > 62
    with db.connect():
        summary = db.get_summary(a, z)
        previous = db.get_summary(before[0].isoformat(), before[1].isoformat())
        points = {r["k"]: r for r in rows(
            f"""SELECT substr(date, 1, {7 if by_month else 10}) AS k,
                       SUM(CASE type WHEN 'income' THEN paise ELSE 0 END) AS income,
                       SUM(CASE type WHEN 'expense' THEN paise ELSE 0 END) AS expense
                FROM transactions WHERE user_id = ? AND date BETWEEN ? AND ? GROUP BY k ORDER BY k""", uid(), a, z)}
        method = rows("""SELECT method, SUM(paise) AS paise FROM transactions WHERE user_id = ? AND type = 'expense'
                         AND date BETWEEN ? AND ? GROUP BY method ORDER BY paise DESC""", uid(), a, z)
        gst = {r["type"]: r["gst"] for r in rows(
            "SELECT type, SUM(gst) AS gst FROM transactions WHERE user_id = ? AND date BETWEEN ? AND ? GROUP BY type",
            uid(), a, z)}
    if period == "custom" and not start:
        keys = list(points)
    elif by_month:
        keys = [f"{m // 12}-{m % 12 + 1:02d}" for m in
                range(first.year * 12 + first.month - 1, last.year * 12 + last.month)]
    else:
        keys = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
    return {
        **summary, "period": period, "savings_rate": _rate(summary),
        "previous": {k: previous[k] for k in ("start", "end", "income", "expense", "balance")} | {"savings_rate": _rate(previous)},
        "trend_by": "month" if by_month else "day",
        "trend": [{"key": k, "income": points[k]["income"] / 100 if k in points else 0,
                   "expense": points[k]["expense"] / 100 if k in points else 0} for k in keys],
        "by_method": {r["method"]: rupees(r["paise"]) for r in method},
        "gst_paid": rupees(gst.get("expense", 0)), "gst_collected": rupees(gst.get("income", 0)),
    }


def _rate(summary) -> int | None:
    """Percent of income that was kept."""
    return round(100 * summary["balance"] / summary["income"]) if summary["income"] else None


def months_back(count: int) -> list[str]:
    """This month and the ones before it, oldest first, as YYYY-MM."""
    now = rules.today().year * 12 + rules.today().month - 1
    return [f"{m // 12}-{m % 12 + 1:02d}" for m in range(now - count + 1, now + 1)]


def monthly(count=12) -> dict:
    """Income and expense of the last months, for charts."""
    keys = months_back(rules.clean_int(count, "Months", 1, 60))
    found = {r["k"]: r for r in rows(
        """SELECT substr(date, 1, 7) AS k, SUM(CASE type WHEN 'income' THEN paise ELSE 0 END) AS income,
                  SUM(CASE type WHEN 'expense' THEN paise ELSE 0 END) AS expense
           FROM transactions WHERE user_id = ? AND date >= ? GROUP BY k""", uid(), keys[0] + "-01")}
    return {"months": [{"key": k, "income": found[k]["income"] / 100 if k in found else 0,
                        "expense": found[k]["expense"] / 100 if k in found else 0} for k in keys]}


def budget_history(count=6) -> dict:
    """Monthly budgets against spending, month by month. Uses today's limits, without carry-forward."""
    with db.connect():
        budgets = rows("SELECT * FROM budgets WHERE user_id = ? AND period = 'month' ORDER BY category", uid())
        result = []
        for b in budgets:
            months = []
            for key in months_back(rules.clean_int(count, "Months", 1, 24)):
                spent = db._spent(b["category"], *map(date.fromisoformat, db.month_range(key)))
                months.append({"key": key, "spent": spent / 100, "over": spent > b["paise"]})
            result.append({"category": b["category"] or "all spending", "limit": b["paise"] / 100, "months": months})
    return {"budgets": result}


# ---------- predictions ----------

def _weighted(values: list[int]) -> int:
    """Average that trusts recent months more."""
    weights = range(1, len(values) + 1)
    return round(sum(v * w for v, w in zip(values, weights)) / sum(weights))


def _history(kind: str) -> list[int]:
    """Totals of up to 6 complete months, oldest first, starting at the user's first record."""
    first = rows("SELECT MIN(date) FROM transactions WHERE user_id = ?", uid())[0][0]
    if not first:
        return []
    key = "income" if kind == "income" else "expense"
    months = [m for m in monthly(7)["months"][:-1] if m["key"] > first[:7] or m["key"] == first[:7] and first[8:] <= "05"]
    return [round(m[key] * 100) for m in months]


def _everyday(start: date) -> dict[str, int]:
    """This month's day-to-day spending by category, in paise.

    Leaves out recurring payments and one-off large ones (over 5 times the usual expense),
    because rent or a hospital bill says nothing about tomorrow.
    """
    items = rows("""SELECT category, paise, date FROM transactions WHERE user_id = ? AND type = 'expense'
                    AND recurring_id IS NULL AND date >= ?""", uid(), (start - timedelta(days=90)).isoformat())
    if not items:
        return {}
    ceiling, totals = 5 * median(r["paise"] for r in items), Counter()
    for r in items:
        if r["date"] >= start.isoformat() and r["paise"] <= ceiling:
            totals[r["category"]] += r["paise"]
    return totals


def forecast() -> dict:
    """Predicted end of this month, next month's spending, and what could be saved."""
    today = rules.today()
    start, end = db.period_range("month", today)
    with db.connect():
        spent = db._spent(None, start, end)
        everyday = _everyday(start)
        daily = sum(everyday.values())
        past, earned = _history("expense"), _history("income")
        due = planning.due_before(end)
        # Bills still to come are known. Everything else continues at the recent daily pace, and early in
        # the month last months' pace counts more, so one big purchase on day 2 does not distort it.
        pace = daily / today.day
        if past:
            usual = max(0, _weighted(past) - (spent - daily) - due["expense"]) / end.day
            trust = min(1, today.day / 15)
            pace = trust * pace + (1 - trust) * usual
        projected = round(spent + due["expense"] + pace * (end.day - today.day))
        income = db.get_summary(start.isoformat(), end.isoformat())["income"]
        over = []
        for b in db.get_budgets()["budgets"]:
            if b["period"] != "month" or b["over_by"] or not b["spent"] or today.day < 5:
                continue
            each_day = everyday.get(b["category"], 0) if b["category"] != "all spending" else daily
            likely = b["spent"] + each_day / 100 / today.day * (end.day - today.day)
            if likely > b["spent"] + b["remaining"]:
                over.append({"category": b["category"], "limit": b["limit"], "spent": b["spent"], "likely": round(likely)})
    result = {
        "spent": spent / 100, "bills_due": due["expense"] / 100, "month_end_expense": projected / 100,
        "month_end_balance": (round(income * 100) + due["income"] - projected) / 100,
        "months_used": len(past), "likely_over_budget": over}
    if past:
        expense, inflow = _weighted(past), _weighted(earned)
        result |= {"next_month_expense": expense / 100, "next_month_income": inflow / 100,
                   "next_month_savings": (inflow - expense) / 100}
    return result


# ---------- unusual spending and tips ----------

def _unusual(start: str) -> list[dict]:
    """Expenses since `start` far above what is normal for their category over the last year."""
    year_ago = (rules.today() - timedelta(days=365)).isoformat()
    groups = defaultdict(list)
    for r in rows("""SELECT id, category, paise, note, date FROM transactions WHERE user_id = ? AND type = 'expense'
                     AND date >= ? AND recurring_id IS NULL""", uid(), year_ago):
        groups[r["category"]].append(r)
    result = []
    for category, items in groups.items():
        for item in items:
            others = [r["paise"] for r in items if r["id"] != item["id"]]
            if item["date"] < start or len(others) < 5:
                continue
            middle = median(others)
            spread = median(abs(p - middle) for p in others)
            if item["paise"] > max(3 * middle, middle + 6 * spread):
                result.append({"id": item["id"], "category": category, "amount": rupees(item["paise"]),
                               "note": item["note"], "date": item["date"], "usual": middle / 100})
    return sorted(result, key=lambda r: -r["amount"])


def insights() -> dict:
    """Forecast, unusual expenses, patterns and ways to save, each with its reason."""
    money, today = planning._money(), rules.today()
    start, _ = db.month_range()
    tips = []
    with db.connect():
        prediction, unusual = forecast(), _unusual((today - timedelta(days=45)).isoformat())
        now = db.get_summary(start, today.isoformat())["expense_by_category"]
        last_first, last_last = db.period_range("month", date.fromisoformat(start) - timedelta(days=1))
        same_day = min(last_first + timedelta(days=today.day - 1), last_last)
        before = db.get_summary(last_first.isoformat(), same_day.isoformat())["expense_by_category"]
        for category, amount in now.items():
            old = before.get(category, 0)
            if old and amount > 1.3 * old and amount - old >= 200:
                tips.append(f"{category.capitalize()}: {money(amount)} so far, against {money(old)} by this day last month.")
        month_ago = (today - timedelta(days=30)).isoformat()
        small = rows("""SELECT note, category, COUNT(*) AS n, SUM(paise) AS paise FROM transactions
                        WHERE user_id = ? AND type = 'expense' AND date > ? AND note <> '' AND recurring_id IS NULL
                        GROUP BY lower(note), category HAVING n >= 4 ORDER BY paise DESC LIMIT 3""", uid(), month_ago)
        for r in small:
            tips.append(f"\u201c{r['note']}\u201d came up {r['n']} times in 30 days: {money(r['paise'] / 100)}. "
                        f"Halving it would save about {money(r['paise'] // 200)} a month.")
        fun = rows("""SELECT COUNT(*), COALESCE(SUM(paise), 0) FROM recurring WHERE user_id = ? AND active AND type = 'expense'
                      AND frequency = 'month' AND category = 'entertainment'""", uid())[0]
        if fun[0]:
            tips.append(f"{fun[0]} entertainment subscription{'s' if fun[0] > 1 else ''}: {money(fun[1] * 12 / 100)} a year. "
                        "Cancel any you do not use.")
        for b in prediction["likely_over_budget"]:
            tips.append(f"{b['category'].capitalize()} may reach {money(b['likely'])} this month, over its {money(b['limit'])} budget.")
        days = rows("""SELECT strftime('%w', date) IN ('0', '6') AS weekend, SUM(paise) AS paise FROM transactions
                       WHERE user_id = ? AND type = 'expense' AND recurring_id IS NULL AND date > ? GROUP BY weekend""",
                    uid(), (today - timedelta(days=56)).isoformat())
    split = {r["weekend"]: r["paise"] for r in days}
    if len(split) == 2 and split[1] / 2 > 1.5 * split[0] / 5:
        tips.append(f"You spend {split[1] / 2 / (split[0] / 5):.1f} times as much on a weekend day as on a weekday.")
    return {"forecast": prediction, "unusual": unusual[:10], "tips": tips}


# ---------- automatic categories ----------

KEYWORDS = {
    "food": "lunch dinner breakfast snack tea chai coffee restaurant cafe swiggy zomato pizza burger biryani dhaba "
            "canteen dominos mcdonalds kfc starbucks bakery juice meal food",
    "groceries": "grocery groceries vegetables fruits milk supermarket kirana bigbasket blinkit zepto dmart instamart "
                 "jiomart ration provision",
    "transport": "taxi cab uber ola rapido auto rickshaw bus metro petrol diesel fuel parking toll fastag",
    "housing": "rent maintenance plumber electrician furniture society",
    "bills": "electricity water gas internet wifi broadband recharge mobile phone airtel jio bsnl postpaid dth bill",
    "shopping": "amazon flipkart myntra ajio meesho nykaa clothes shoes shirt mall decathlon croma",
    "health": "doctor medicine pharmacy hospital medical clinic dentist apollo pharmeasy gym lab",
    "entertainment": "movie netflix hotstar spotify prime cinema pvr inox game concert youtube",
    "education": "book books course fees tuition school college udemy exam stationery",
    "travel": "flight hotel train irctc airbnb oyo makemytrip indigo trip redbus goibibo visa",
    "salary": "salary payroll wages stipend", "business": "client invoice freelance sales",
    "gift": "gift birthday wedding", "interest": "interest dividend fd",
}
_WORD_CATEGORY = {word: category for category, words in KEYWORDS.items() for word in words.split()}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]{2,}", text.lower())}


def suggest_category(note, type="expense") -> dict:
    """Guess a category from the user's own past choices first, then from common words.

    The first part is a naive Bayes classifier. It retrains on every call, so correcting a
    category is all it takes to teach it.
    """
    words = _words(str(note or ""))
    nothing = {"category": None, "source": None}
    if not words:
        return nothing
    with db.connect():
        known = [c["name"] for c in db.get_categories()[rules.clean_type(type)]]
        past = rows("""SELECT note, category FROM transactions WHERE user_id = ? AND type = ? AND note <> ''
                       ORDER BY id DESC LIMIT 2000""", uid(), type)
    totals, counts = Counter(), defaultdict(Counter)
    for r in past:
        totals[r["category"]] += 1
        counts[r["category"]].update(_words(r["note"]))
    seen = {w for w in words if any(w in c for c in counts.values())}
    if seen:
        score = {c: math.log(n) + sum(math.log((counts[c][w] + 0.1) / (n + 0.2)) for w in seen) for c, n in totals.items()}
        best = max(score, key=score.get)
        share = 1 / sum(math.exp(s - score[best]) for s in score.values())
        if share >= 0.6:
            return {"category": best, "source": "your past records"}
    for category in known:  # a category's own name, such as a custom "pets"
        if _words(category) & words and category != "other":
            return {"category": category, "source": "common words"}
    votes = Counter(_WORD_CATEGORY[w] for w in words if _WORD_CATEGORY.get(w) in known)
    return {"category": votes.most_common(1)[0][0], "source": "common words"} if votes else nothing
