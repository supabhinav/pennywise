"""SQLite storage: one local file, with every row owned by one user.

Amounts are whole paise, so totals never have rounding errors. Every query filters by uid(),
and composite foreign keys stop a row from pointing at another user's account or category.
"""

import os
import sqlite3
from calendar import monthrange
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import rules

ROOT = Path(__file__).resolve().parent.parent
MAX_ROWS = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    password TEXT NOT NULL, recovery TEXT NOT NULL, pin TEXT,
    currency TEXT NOT NULL DEFAULT 'INR', onboarded INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    expires TEXT NOT NULL, locked INTEGER NOT NULL DEFAULT 0, pin_failures INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    name TEXT NOT NULL, kind TEXT NOT NULL, opening INTEGER NOT NULL DEFAULT 0,
    credit_limit INTEGER, due_day INTEGER, archived INTEGER NOT NULL DEFAULT 0,
    UNIQUE (user_id, name), UNIQUE (user_id, id)
);
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    type TEXT NOT NULL CHECK (type IN ('expense', 'income')), name TEXT NOT NULL,
    icon TEXT NOT NULL, color TEXT NOT NULL, UNIQUE (user_id, type, name)
);
CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    mime TEXT NOT NULL, data BLOB NOT NULL, UNIQUE (user_id, id)
);
CREATE TABLE IF NOT EXISTS recurring (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    name TEXT NOT NULL, type TEXT NOT NULL CHECK (type IN ('expense', 'income')),
    paise INTEGER NOT NULL CHECK (paise > 0), category TEXT NOT NULL, account_id INTEGER NOT NULL,
    method TEXT NOT NULL, frequency TEXT NOT NULL, next_date TEXT NOT NULL, day INTEGER NOT NULL,
    auto INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1,
    paid INTEGER NOT NULL DEFAULT 0, payments INTEGER, principal INTEGER, rate TEXT,
    UNIQUE (user_id, id),
    FOREIGN KEY (user_id, type, category) REFERENCES categories (user_id, type, name) ON UPDATE CASCADE,
    FOREIGN KEY (user_id, account_id) REFERENCES accounts (user_id, id)
);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    type TEXT NOT NULL CHECK (type IN ('expense', 'income')), paise INTEGER NOT NULL CHECK (paise > 0),
    category TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', date TEXT NOT NULL,
    account_id INTEGER NOT NULL, method TEXT NOT NULL, gst INTEGER NOT NULL DEFAULT 0,
    original TEXT NOT NULL DEFAULT '', receipt_id INTEGER, recurring_id INTEGER,
    FOREIGN KEY (user_id, type, category) REFERENCES categories (user_id, type, name) ON UPDATE CASCADE,
    FOREIGN KEY (user_id, account_id) REFERENCES accounts (user_id, id),
    FOREIGN KEY (user_id, receipt_id) REFERENCES receipts (user_id, id),
    FOREIGN KEY (user_id, recurring_id) REFERENCES recurring (user_id, id)
);
CREATE INDEX IF NOT EXISTS transactions_date ON transactions (user_id, date);
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, paise INTEGER NOT NULL CHECK (paise > 0),
    date TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', CHECK (from_id <> to_id),
    FOREIGN KEY (user_id, from_id) REFERENCES accounts (user_id, id),
    FOREIGN KEY (user_id, to_id) REFERENCES accounts (user_id, id)
);
CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    type TEXT NOT NULL DEFAULT 'expense', category TEXT, period TEXT NOT NULL,
    paise INTEGER NOT NULL CHECK (paise > 0), carry INTEGER NOT NULL DEFAULT 0, since TEXT NOT NULL,
    FOREIGN KEY (user_id, type, category) REFERENCES categories (user_id, type, name)
        ON UPDATE CASCADE ON DELETE CASCADE
);
CREATE UNIQUE INDEX IF NOT EXISTS budgets_one ON budgets (user_id, period, ifnull(category, ''));
CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    name TEXT NOT NULL, target INTEGER NOT NULL CHECK (target > 0), deadline TEXT
);
CREATE TABLE IF NOT EXISTS goal_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER NOT NULL REFERENCES goals ON DELETE CASCADE,
    paise INTEGER NOT NULL, date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    title TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('log', 'plan')), body TEXT NOT NULL DEFAULT '',
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, code TEXT NOT NULL UNIQUE,
    owner_id INTEGER REFERENCES users ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT, group_id INTEGER NOT NULL REFERENCES groups ON DELETE CASCADE,
    name TEXT NOT NULL, user_id INTEGER REFERENCES users ON DELETE SET NULL,
    UNIQUE (group_id, name), UNIQUE (group_id, user_id), UNIQUE (group_id, id)
);
CREATE TABLE IF NOT EXISTS shared (
    id INTEGER PRIMARY KEY AUTOINCREMENT, group_id INTEGER NOT NULL REFERENCES groups ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('expense', 'settlement')), payer_id INTEGER NOT NULL,
    paise INTEGER NOT NULL CHECK (paise > 0), note TEXT NOT NULL, date TEXT NOT NULL,
    created_by INTEGER REFERENCES users ON DELETE SET NULL,
    FOREIGN KEY (group_id, payer_id) REFERENCES members (group_id, id)
);
CREATE TABLE IF NOT EXISTS shares (
    shared_id INTEGER NOT NULL REFERENCES shared ON DELETE CASCADE,
    member_id INTEGER NOT NULL REFERENCES members, paise INTEGER NOT NULL CHECK (paise >= 0),
    PRIMARY KEY (shared_id, member_id)
);
"""

_user: ContextVar[int | None] = ContextVar("user", default=None)
_open: ContextVar[sqlite3.Connection | None] = ContextVar("open", default=None)
_ready: set[str] = set()


def db_path() -> Path:
    return Path(os.environ.get("MONEY_DB") or ROOT / "data" / "pennywise.db")


@contextmanager
def as_user(user_id: int):
    """Everything inside works on this user's data only."""
    token = _user.set(user_id)
    try:
        yield
    finally:
        _user.reset(token)


def uid() -> int:
    """The current user. MONEY_USER sets it for the MCP server, which serves one user."""
    user = _user.get() or int(os.environ.get("MONEY_USER") or 0)
    if not user:
        raise PermissionError("Please log in.")
    return user


@contextmanager
def connect():
    """One database transaction. A nested connect() joins the outer one."""
    if (outer := _open.get()) is not None:
        yield outer
        return
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    token = _open.set(con)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        if str(path) not in _ready or path.stat().st_size == 0:
            con.executescript(SCHEMA)
            _ready.add(str(path))
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
        except BaseException:
            con.execute("ROLLBACK")
            raise
        con.execute("COMMIT")
    except sqlite3.IntegrityError as error:
        if "UNIQUE" in str(error):
            raise ValueError("That name is already used.") from None
        raise ValueError("That is still used by other records, or does not exist.") from None
    finally:
        _open.reset(token)
        con.close()


def rows(sql: str, *args) -> list[sqlite3.Row]:
    with connect() as con:
        return con.execute(sql, args).fetchall()


def run(sql: str, *args) -> int:
    """Run one write and return the new row's id."""
    with connect() as con:
        return con.execute(sql, args).lastrowid


_LABELS = {"categories": "category", "recurring": "recurring payment"}


def owned(table: str, row_id) -> sqlite3.Row:
    """One of the current user's rows. `table` is always a name from this code."""
    found = rows(f"SELECT * FROM {table} WHERE id = ? AND user_id = ?", row_id, uid())
    if not found:
        raise ValueError(f"There is no {_LABELS.get(table, table.rstrip('s'))} with id {row_id}.")
    return found[0]


def rupees(paise):
    return None if paise is None else paise / 100


# ---------- dates ----------

def month_range(month: str | None = None) -> tuple[str, str]:
    """First and last day of a YYYY-MM month (default: this month)."""
    month = month or rules.today().strftime("%Y-%m")
    first = rules.clean_date(f"{month}-01", allow_future=True)
    return first, f"{month}-{monthrange(int(month[:4]), int(month[5:7]))[1]:02d}"


def period_range(period: str, day: date) -> tuple[date, date]:
    """The week (Monday first), month, year or April-March financial year that holds `day`."""
    if period == "week":
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=6)
    if period == "month":
        start, end = month_range(day.strftime("%Y-%m"))
        return date.fromisoformat(start), date.fromisoformat(end)
    if period == "year":
        return date(day.year, 1, 1), date(day.year, 12, 31)
    if period == "financial year":
        year = day.year if day.month >= 4 else day.year - 1
        return date(year, 4, 1), date(year + 1, 3, 31)
    raise ValueError("Period must be week, month, year or financial year.")


def _period(start: str | None, end: str | None) -> tuple[str, str]:
    """A date range; with neither end given, this month."""
    if not start and not end:
        return month_range()
    start = rules.clean_date(start, allow_future=True) if start else "0001-01-01"
    end = rules.clean_date(end, allow_future=True) if end else rules.today().isoformat()
    if start > end:
        raise ValueError("Start date must not be after end date.")
    return start, end


# ---------- accounts and transfers ----------

def _account(account_id=None) -> int:
    """Check an account id, or pick the user's first open account."""
    if account_id:
        account = owned("accounts", account_id)
        if account["archived"]:
            raise ValueError("That account is closed.")
        return account["id"]
    found = rows("SELECT id FROM accounts WHERE user_id = ? AND NOT archived ORDER BY id LIMIT 1", uid())
    if not found:
        raise ValueError("Add an account first.")
    return found[0]["id"]


def get_accounts() -> dict:
    found = rows(
        """SELECT a.*, a.opening
             + (SELECT COALESCE(SUM(CASE type WHEN 'income' THEN paise ELSE -paise END), 0)
                FROM transactions WHERE account_id = a.id)
             + (SELECT COALESCE(SUM(paise), 0) FROM transfers WHERE to_id = a.id)
             - (SELECT COALESCE(SUM(paise), 0) FROM transfers WHERE from_id = a.id) AS balance
           FROM accounts a WHERE user_id = ? ORDER BY archived, id""", uid())
    return {
        "total_balance": sum(r["balance"] for r in found if not r["archived"]) / 100,
        "accounts": [{
            "id": r["id"], "name": r["name"], "kind": r["kind"], "opening": rupees(r["opening"]),
            "balance": rupees(r["balance"]), "credit_limit": rupees(r["credit_limit"]),
            "due_day": r["due_day"], "archived": bool(r["archived"]),
        } for r in found]}


def _account_values(name, kind, opening, credit_limit, due_day) -> tuple:
    kind = rules.clean_choice("Account type", kind, rules.ACCOUNT_KINDS)
    card = kind == "credit card"
    return (rules.clean_name(name), kind, rules.signed_paise(opening),
            rules.to_paise(credit_limit) if card and credit_limit else None,
            rules.clean_int(due_day, "Due day", 1, 31) if card and due_day else None)


def add_account(name, kind, opening=0, credit_limit=None, due_day=None) -> dict:
    values = _account_values(name, kind, opening, credit_limit, due_day)
    return {"id": run("INSERT INTO accounts (user_id, name, kind, opening, credit_limit, due_day) VALUES (?,?,?,?,?,?)",
                      uid(), *values)}


def update_account(id, name, kind, opening=0, credit_limit=None, due_day=None, archived=False) -> dict:
    values = _account_values(name, kind, opening, credit_limit, due_day)
    with connect():
        owned("accounts", id)
        run("UPDATE accounts SET name=?, kind=?, opening=?, credit_limit=?, due_day=?, archived=? WHERE id=?",
            *values, bool(archived), id)
        _account()  # at least one must stay open
    return {"id": id}


def delete_account(id) -> dict:
    with connect():
        owned("accounts", id)
        if rows("""SELECT 1 FROM transactions WHERE account_id = ?1 UNION SELECT 1 FROM recurring WHERE account_id = ?1
                   UNION SELECT 1 FROM transfers WHERE ?1 IN (from_id, to_id)""", id):
            raise ValueError("This account has records. Close it instead, so your history stays correct.")
        run("DELETE FROM accounts WHERE id = ?", id)
        _account()
    return {"id": id}


def add_transfer(from_id, to_id, amount, date=None, note="") -> dict:
    with connect():
        if _account(from_id) == _account(to_id):
            raise ValueError("Choose two different accounts.")
        return {"id": run("INSERT INTO transfers (user_id, from_id, to_id, paise, date, note) VALUES (?,?,?,?,?,?)",
                          uid(), from_id, to_id, rules.to_paise(amount),
                          rules.clean_date(date or rules.today().isoformat()), rules.clean_note(note))}


def list_transfers() -> dict:
    found = rows("""SELECT t.*, a.name AS source, b.name AS target FROM transfers t
                    JOIN accounts a ON a.id = t.from_id JOIN accounts b ON b.id = t.to_id
                    WHERE t.user_id = ? ORDER BY t.date DESC, t.id DESC LIMIT 100""", uid())
    return {"transfers": [{"id": r["id"], "from": r["source"], "to": r["target"], "amount": rupees(r["paise"]),
                           "date": r["date"], "note": r["note"]} for r in found]}


def delete_transfer(id) -> dict:
    with connect():
        owned("transfers", id)
        run("DELETE FROM transfers WHERE id = ?", id)
    return {"id": id}


# ---------- categories ----------

def get_categories() -> dict:
    result = {kind: [] for kind in rules.TYPES}
    for r in rows("SELECT * FROM categories WHERE user_id = ? ORDER BY name = 'other', id", uid()):
        result[r["type"]].append({k: r[k] for k in ("id", "name", "icon", "color")})
    return result


def clean_category(kind: str, category) -> str:
    allowed = [c["name"] for c in get_categories()[rules.clean_type(kind)]]
    if category not in allowed:
        raise ValueError(f"Category for {kind} must be one of: {', '.join(allowed)}.")
    return category


def _category_values(name, icon, color) -> tuple:
    if len(color) != 7 or color[0] != "#" or not all(c in "0123456789abcdef" for c in color[1:].lower()):
        raise ValueError("Color must look like #1971c2.")
    return rules.clean_name(name, limit=24).lower(), rules.clean_name(icon, "Icon", 8), color


def add_category(type, name, icon="🏷️", color="#868e96") -> dict:
    return {"id": run("INSERT INTO categories (user_id, type, name, icon, color) VALUES (?,?,?,?,?)",
                      uid(), rules.clean_type(type), *_category_values(name, icon, color))}


def update_category(id, name, icon, color) -> dict:
    """Renaming also updates every record that uses the category."""
    with connect():
        owned("categories", id)
        run("UPDATE categories SET name=?, icon=?, color=? WHERE id=?", *_category_values(name, icon, color), id)
    return {"id": id}


def delete_category(id) -> dict:
    with connect():
        owned("categories", id)
        run("DELETE FROM categories WHERE id = ?", id)
    return {"id": id}


# ---------- transactions ----------

def _row(row) -> dict:
    result = {
        "id": row["id"], "type": row["type"], "amount": row["paise"] / 100, "category": row["category"],
        "note": row["note"], "date": row["date"], "account": row["account"], "account_id": row["account_id"],
        "method": row["method"]}
    if row["gst"]:
        result["gst"] = rupees(row["gst"])
    for key in ("original", "receipt_id", "recurring_id"):
        if row[key]:
            result[key] = row[key]
    return result


_SELECT = "SELECT t.*, a.name AS account FROM transactions t JOIN accounts a ON a.id = t.account_id"


def _get(tx_id) -> dict:
    found = rows(f"{_SELECT} WHERE t.id = ? AND t.user_id = ?", tx_id, uid())
    if not found:
        raise ValueError(f"There is no transaction with id {tx_id}.")
    return _row(found[0])


def _gst(gst, paise: int) -> int:
    value = rules.signed_paise(gst)
    if not 0 <= value < paise:
        raise ValueError("GST must be less than the amount.")
    return value


def add_transaction(type, amount, category, note="", date=None, account_id=None, method=None, gst=0,
                    currency=None, rate=None, receipt_id=None, recurring_id=None) -> dict:
    """Save one record. With `currency` and `rate`, `amount` is foreign money and is converted."""
    original = ""
    with connect():
        home = rows("SELECT currency FROM users WHERE id = ?", uid())[0]["currency"]
        if currency and currency != home:
            rules.clean_choice("Currency", currency, rules.CURRENCIES)
            rules.to_paise(amount)
            try:
                rate = Decimal(str(rate))
                if not rate.is_finite() or rate <= 0:
                    raise InvalidOperation
            except InvalidOperation:
                raise ValueError(f"Enter the exchange rate from {currency} to {home}.") from None
            original = f"{rules.money(float(amount), currency)} at {rate}"
            amount = (Decimal(str(amount)) * rate).quantize(Decimal("0.01"))
        paise = rules.to_paise(amount)
        if receipt_id:
            owned("receipts", receipt_id)
        account = _account(account_id)
        if not method:
            kind = owned("accounts", account)["kind"]
            method = kind if kind in ("cash", "credit card") else "upi"
        new_id = run(
            """INSERT INTO transactions (user_id, type, paise, category, note, date, account_id, method, gst,
                                         original, receipt_id, recurring_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            uid(), rules.clean_type(type), paise, clean_category(type, category), rules.clean_note(note),
            rules.clean_date(date or rules.today().isoformat()), account,
            rules.clean_choice("Payment method", method, rules.METHODS), _gst(gst, paise), original,
            receipt_id or None, recurring_id)
        return _get(new_id)


def update_transaction(id, amount=None, category=None, note=None, date=None, account_id=None,
                       method=None, gst=None) -> dict:
    with connect():
        old = _get(id)
        paise = rules.to_paise(old["amount"] if amount is None else amount)
        run("UPDATE transactions SET paise=?, category=?, note=?, date=?, account_id=?, method=?, gst=?, original=? WHERE id=?",
            paise, clean_category(old["type"], old["category"] if category is None else category),
            rules.clean_note(old["note"] if note is None else note),
            rules.clean_date(old["date"] if date is None else date),
            old["account_id"] if account_id in (None, old["account_id"]) else _account(account_id),
            rules.clean_choice("Payment method", method or old["method"], rules.METHODS),
            _gst(old.get("gst", 0) if gst is None else gst, paise),
            old.get("original", "") if paise == rules.to_paise(old["amount"]) else "", id)
        return _get(id)


def delete_transactions(ids) -> list[dict]:
    """Delete all the given transactions, or none if any id is unknown."""
    if not ids:
        raise ValueError("Give at least one transaction id.")
    with connect():
        found = [_get(tx_id) for tx_id in dict.fromkeys(ids)]
        for row in found:
            run("DELETE FROM transactions WHERE id = ?", row["id"])
            if "receipt_id" in row and not rows("SELECT 1 FROM transactions WHERE receipt_id = ?", row["receipt_id"]):
                run("DELETE FROM receipts WHERE id = ?", row["receipt_id"])
        return found


def list_transactions(start=None, end=None, type=None, category=None, search=None, ids=None, order="newest",
                      limit=50, offset=0, account_id=None, method=None, min_amount=None, max_amount=None) -> dict:
    """Matching transactions, plus totals over every match (not only the rows shown)."""
    where, args = ["t.user_id = ?"], [uid()]
    if ids:
        where.append(f"t.id IN ({','.join('?' * len(ids))})")
        args += ids
    if start or end:
        where.append("t.date BETWEEN ? AND ?")
        args += _period(start, end)
    for column, value in (("type", type), ("category", category), ("account_id", account_id), ("method", method)):
        if value:
            where.append(f"t.{column} = ?")
            args.append(value)
    if search:
        where.append("instr(lower(t.note), lower(?)) > 0")
        args.append(search)
    if min_amount:
        where.append("t.paise >= ?")
        args.append(rules.to_paise(min_amount))
    if max_amount:
        where.append("t.paise <= ?")
        args.append(rules.to_paise(max_amount))
    clause = "WHERE " + " AND ".join(where)
    sort = "t.paise DESC, t.id DESC" if order == "largest" else "t.date DESC, t.id DESC"
    with connect():
        count, income, expense = rows(
            f"""SELECT COUNT(*), COALESCE(SUM(CASE type WHEN 'income' THEN paise END), 0),
                       COALESCE(SUM(CASE type WHEN 'expense' THEN paise END), 0)
                FROM transactions t {clause}""", *args)[0]
        found = rows(f"{_SELECT} {clause} ORDER BY {sort} LIMIT ? OFFSET ?",
                     *args, max(1, min(int(limit), MAX_ROWS)), max(0, int(offset)))
    return {"count": count, "total_income": income / 100, "total_expense": expense / 100,
            "transactions": [_row(row) for row in found]}


def get_summary(start=None, end=None) -> dict:
    start, end = _period(start, end)
    found = rows("""SELECT type, category, SUM(paise) AS paise FROM transactions
                    WHERE user_id = ? AND date BETWEEN ? AND ? GROUP BY type, category ORDER BY paise DESC""",
                 uid(), start, end)
    totals = {kind: sum(r["paise"] for r in found if r["type"] == kind) for kind in rules.TYPES}
    return {
        "start": start, "end": end,
        "income": totals["income"] / 100, "expense": totals["expense"] / 100,
        "balance": (totals["income"] - totals["expense"]) / 100,
        "expense_by_category": {r["category"]: r["paise"] / 100 for r in found if r["type"] == "expense"},
        "income_by_category": {r["category"]: r["paise"] / 100 for r in found if r["type"] == "income"},
    }


# ---------- budgets ----------

BUDGET_PERIODS = ("week", "month", "year")
MAX_CARRY = 60  # how many past periods can add up


def set_budget(category, amount, period="month", carry=False) -> dict:
    """Set a spending limit. No category means all spending. An amount of 0 removes it."""
    category = category or None
    rules.clean_choice("Budget period", period, BUDGET_PERIODS)
    with connect():
        if category:
            clean_category("expense", category)
        same = (uid(), period, category)
        if amount in (0, "0"):
            run("DELETE FROM budgets WHERE user_id = ? AND period = ? AND category IS ?", *same)
            return {"category": category, "period": period, "limit": None}
        paise = rules.to_paise(amount)
        if rows("SELECT 1 FROM budgets WHERE user_id = ? AND period = ? AND category IS ?", *same):
            run("UPDATE budgets SET paise = ?, carry = ? WHERE user_id = ? AND period = ? AND category IS ?",
                paise, bool(carry), *same)
        else:
            run("INSERT INTO budgets (user_id, period, category, paise, carry, since) VALUES (?,?,?,?,?,?)",
                *same, paise, bool(carry), rules.today().isoformat())
    return {"category": category, "period": period, "limit": paise / 100}


def _spent(category, start: date, end: date) -> int:
    return rows("""SELECT COALESCE(SUM(paise), 0) FROM transactions WHERE user_id = ?1 AND type = 'expense'
                   AND (?2 IS NULL OR category = ?2) AND date BETWEEN ?3 AND ?4""",
                uid(), category, start.isoformat(), end.isoformat())[0][0]


def get_budgets(month=None) -> dict:
    """Each budget compared with spending. `month` is YYYY-MM; weekly budgets use its last week so far."""
    start, end = month_range(month)
    today = rules.today()
    day = today if start <= today.isoformat() <= end else date.fromisoformat(end)
    result = []
    with connect():
        for b in rows("SELECT * FROM budgets WHERE user_id = ? ORDER BY category IS NOT NULL, category, period", uid()):
            first, last = period_range(b["period"], day)
            carried = 0
            if b["carry"]:
                past, since = [], date.fromisoformat(b["since"])
                before = first - timedelta(days=1)
                while before >= since and len(past) < MAX_CARRY:
                    past.append(period_range(b["period"], before))
                    before = past[-1][0] - timedelta(days=1)
                for a, z in reversed(past):
                    carried = max(0, b["paise"] + carried - _spent(b["category"], a, z))
            cap, spent = b["paise"] + carried, _spent(b["category"], first, last)
            result.append({
                "id": b["id"], "category": b["category"] or "all spending", "period": b["period"],
                "limit": b["paise"] / 100, "carry": bool(b["carry"]), "carried": carried / 100,
                "start": first.isoformat(), "end": last.isoformat(), "spent": spent / 100,
                "remaining": max(cap - spent, 0) / 100, "over_by": max(spent - cap, 0) / 100,
                "percent_used": round(100 * spent / cap)})
    return {"month": start[:7], "budgets": result}
