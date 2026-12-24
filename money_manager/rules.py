"""Validation rules shared by the database, the MCP server and the guardrails."""

import os
from datetime import date
from decimal import Decimal, InvalidOperation

# Every new user starts with these and can change them: name, icon, color.
DEFAULT_CATEGORIES = {
    "expense": (
        ("food", "🍽️", "#e8590c"), ("groceries", "🛒", "#2f9e44"), ("transport", "🚕", "#1971c2"),
        ("housing", "🏠", "#9c36b5"), ("bills", "💡", "#f08c00"), ("shopping", "🛍️", "#c2255c"),
        ("health", "💊", "#e03131"), ("entertainment", "🎬", "#6741d9"), ("education", "📚", "#0c8599"),
        ("travel", "✈️", "#3b5bdb"), ("other", "📦", "#868e96"),
    ),
    "income": (
        ("salary", "💼", "#2f9e44"), ("business", "🏪", "#1971c2"), ("gift", "🎁", "#c2255c"),
        ("interest", "🏦", "#0c8599"), ("other", "📦", "#868e96"),
    ),
}
TYPES = tuple(DEFAULT_CATEGORIES)
METHODS = ("cash", "upi", "debit card", "credit card", "bank transfer", "other")
ACCOUNT_KINDS = ("cash", "bank", "savings", "credit card")
CURRENCIES = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "AED": "AED ", "SGD": "S$", "AUD": "A$", "CAD": "C$"}

MAX_AMOUNT = Decimal("100000000")  # 10 crore
MAX_NOTE = 200


def today() -> date:
    """Today's date. MONEY_TODAY fixes it so evals and tests are repeatable."""
    fixed = os.environ.get("MONEY_TODAY")
    return date.fromisoformat(fixed) if fixed else date.today()


def to_paise(amount) -> int:
    """Check an amount in rupees and convert it to whole paise."""
    try:
        if isinstance(amount, bool):
            raise ValueError
        value = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        raise ValueError("Amount must be a number.") from None
    if not value.is_finite() or value <= 0:
        raise ValueError("Amount must be greater than 0.")
    if value > MAX_AMOUNT:
        raise ValueError(f"Amount must not be more than {MAX_AMOUNT:,}.")
    paise = value * 100
    if paise != paise.to_integral_value():
        raise ValueError("Amount can have at most 2 decimal places.")
    return int(paise)


def clean_type(kind) -> str:
    return clean_choice("Type", kind, TYPES)


def clean_choice(label: str, value, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{label} must be one of: {', '.join(allowed)}.")
    return value


def clean_name(value, label: str = "Name", limit: int = 40) -> str:
    text = " ".join(str(value or "").split())
    if not 1 <= len(text) <= limit:
        raise ValueError(f"{label} must be 1 to {limit} characters.")
    return text


def clean_int(value, label: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not str(value).strip().isdecimal() or not low <= int(value) <= high:
        raise ValueError(f"{label} must be a whole number from {low} to {high}.")
    return int(value)


def signed_paise(amount) -> int:
    """Like to_paise, but 0 and negative amounts are allowed (opening balances)."""
    text = str(amount if amount not in (None, "") else 0).strip()
    if text.startswith("-"):
        return -signed_paise(text[1:])
    try:
        return 0 if Decimal(text) == 0 else to_paise(text)
    except InvalidOperation:
        raise ValueError("Amount must be a number.") from None


def money(amount, currency: str = "INR") -> str:
    """₹1,25,000.50: Indian digit groups for rupees, thousands for other currencies."""
    whole, cents = f"{abs(amount):.2f}".split(".")
    if currency == "INR" and len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while head:
            parts.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join([*parts, tail])
    else:
        whole = f"{int(whole):,}"
    return f"{'-' if amount < 0 else ''}{CURRENCIES[currency]}{whole}{'' if cents == '00' else '.' + cents}"


def clean_date(value, *, allow_future: bool = False) -> str:
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("Date must look like YYYY-MM-DD.") from None
    if day > today() and not allow_future:
        raise ValueError("Date cannot be in the future.")
    return day.isoformat()


def clean_note(note) -> str:
    note = " ".join(str(note or "").split())
    if len(note) > MAX_NOTE:
        raise ValueError(f"Note must be {MAX_NOTE} characters or fewer.")
    return note
