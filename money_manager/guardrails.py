"""Safety checks done in code, so they hold even if the model ignores its prompt.

1. Input  - check_input():      before a message is sent to the model
2. Tool   - check_tool_call():  before a tool runs
            confirm_reason():   which calls need a human "yes"
3. Output - unverified_amounts(): before an answer is shown
"""

import re

from . import rules

MAX_INPUT = 1000
MAX_ROUNDS = 5       # times per message the model may go back to its tools
MAX_TOOL_CALLS = 20  # tool calls per message, over all rounds
CONFIRM_ABOVE = 100_000  # rupees

READ_TOOLS = {"list_transactions", "get_summary", "get_budgets", "get_accounts", "get_categories", "get_bills",
              "get_goals", "get_insights"}
WRITE_TOOLS = {"add_transaction", "update_transaction", "delete_transactions", "set_budget"}
ALLOWED_TOOLS = READ_TOOLS | WRITE_TOOLS


class Blocked(Exception):
    """A guardrail stopped the request. The message is safe to show to the user."""


# ---------- 1. input ----------

def _is_card_number(digits: str) -> bool:
    """Luhn checksum, which every real card number passes."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def check_input(text: str) -> str:
    text = text.strip()
    if not text:
        raise Blocked("Please type a message.")
    if len(text) > MAX_INPUT:
        raise Blocked(f"That message is too long. Please keep it under {MAX_INPUT} characters.")
    for match in re.findall(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)", text):
        if _is_card_number(re.sub(r"\D", "", match)):
            raise Blocked("That looks like a card number, so I did not send it. Please remove it and try again.")
    return text


def negative_amounts(text: str) -> set[float]:
    """Amounts typed with a minus, such as -500. Dates and ranges like 12-03-2026 do not count."""
    return {_value(m[1], None) for m in re.finditer(rf"(?<![\w.)-])[-−](?:₹|rs\.?\s?)?({_NUMBER})", text, re.I)}


# ---------- 2. tools ----------

def check_tool_call(name: str, args: dict, negative: set[float] = frozenset()) -> None:
    """Raise ValueError for a call that must not run. The model sees the reason."""
    if name not in ALLOWED_TOOLS:
        raise ValueError(f"The tool {name} is not allowed.")
    if name in ("add_transaction", "update_transaction") and args.get("amount") is not None:
        rules.to_paise(args["amount"])
        if round(float(args["amount"]), 2) in negative:
            raise ValueError("The user wrote this amount with a minus. Save nothing and ask what they meant.")
    if name == "add_transaction":
        rules.clean_type(args.get("type"))
    if name == "delete_transactions":
        ids = args.get("ids")
        if not isinstance(ids, list) or not ids or not all(type(i) is int for i in ids):
            raise ValueError("ids must be a list of transaction ids.")


def confirm_reason(name: str, args: dict) -> str | None:
    """Why this call needs the user's yes, or None if it can run straight away."""
    if name == "delete_transactions":
        count = len(set(args["ids"]))
        return f"Permanently delete {count} transaction{'s' if count != 1 else ''}?"
    if name in ("add_transaction", "update_transaction") and float(args.get("amount") or 0) > CONFIRM_ABOVE:
        return f"Save a large amount of ₹{float(args['amount']):,.2f}?"
    return None


# ---------- 3. output ----------

_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_UNIT = r"(?:\s*(k|thousand|lakhs?|lacs?|crores?|cr)\b)?"
_UNIT_VALUE = {"k": 1e3, "t": 1e3, "l": 1e5, "c": 1e7}
_MONEY = re.compile(
    rf"(?:₹|\brs\.?|\binr)\s*[-−]?\s*({_NUMBER}){_UNIT}"
    rf"|({_NUMBER}){_UNIT}\s*(?:₹|\brupees?\b|\brs\b|\binr\b)", re.I)
_NOT_MONEY = {"id", "ids", "count", "percent_used", "percent", "account_id", "receipt_id", "recurring_id",
              "due_day", "paid_count", "payments", "rate", "months_used"}


def _value(number: str, unit: str | None) -> float:
    return round(float(number.replace(",", "")) * (_UNIT_VALUE[unit[0].lower()] if unit else 1), 2)


def money_in_text(text: str) -> set[float]:
    """Amounts written as money, such as ₹1,200 or 500 rupees or ₹1.5 lakh."""
    text = text.replace("*", "")
    return {_value(m[1] or m[3], m[2] or m[4]) for m in _MONEY.finditer(text)}


def numbers_in_text(text: str) -> set[float]:
    """Every number the user typed, which the answer may repeat."""
    return {_value(m[1], m[2]) for m in re.finditer(rf"({_NUMBER}){_UNIT}", text, re.I)}


def amounts_in_result(data) -> set[float]:
    """Every amount inside a tool result, skipping ids, counts and percentages."""
    if isinstance(data, dict):
        return set().union(*(amounts_in_result(v) for k, v in data.items() if k not in _NOT_MONEY))
    if isinstance(data, list):
        return set().union(*map(amounts_in_result, data))
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        return {round(abs(data), 2)}
    return set()


def unverified_amounts(answer: str, known: set[float]) -> list[float]:
    """Amounts in the answer that came from neither a tool nor the user."""
    return sorted(money_in_text(answer) - known)
