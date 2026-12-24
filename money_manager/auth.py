"""User accounts: passwords, sessions, recovery codes and the PIN lock.

Passwords, PINs and recovery codes are stored only as salted scrypt hashes, and session tokens
only as SHA-256 hashes, so the database file never contains a usable secret.
"""

import hashlib
import hmac
import re
import secrets
import time
from datetime import UTC, datetime, timedelta

from . import db, rules

SESSION_DAYS = 30
HASH_COST = 2**14
MAX_FAILURES, FAILURE_WINDOW = 5, 300  # wrong tries, seconds
MAX_FAILURES_ANYWHERE = 30  # for one username, or for invite codes, from all addresses together
_COMMON = {"password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123", "11111111",
           "00000000", "iloveyou", "abc12345", "abcd1234", "india123", "pennywise"}
_failures: dict[str, list[float]] = {}


class TooMany(Exception):
    """Too many wrong tries."""


def _hash(secret: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(secret.encode(), salt=salt, n=HASH_COST, r=8, p=5).hex()}"


def _matches(secret, stored: str) -> bool:
    return hmac.compare_digest(_hash(str(secret or ""), bytes.fromhex(stored.split("$")[0])), stored)


_DUMMY = _hash("no such user")  # so an unknown username takes as long as a wrong password


def _guard(key: str) -> None:
    now = time.monotonic()
    for old in [k for k, times in _failures.items() if now - times[-1] > FAILURE_WINDOW]:
        del _failures[old]
    if len(_failures.get(key, ())) >= MAX_FAILURES or len(_failures.get(_anywhere(key), ())) >= MAX_FAILURES_ANYWHERE:
        raise TooMany("Too many wrong tries. Please wait 5 minutes.")


def _anywhere(key: str) -> str:
    """The same name without the address, so changing addresses does not give endless tries."""
    return "*/" + key.partition("/")[2]


def _failed(key: str, message: str):
    for name in (key, _anywhere(key)):
        _failures.setdefault(name, []).append(time.monotonic())
    raise ValueError(message)


def _username(value) -> str:
    name = str(value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9_.-]{3,30}", name):
        raise ValueError("Username must be 3 to 30 letters, numbers, dots, dashes or underscores.")
    return name


def _password(value) -> str:
    if not isinstance(value, str) or not 8 <= len(value) <= 200:
        raise ValueError("Password must have at least 8 characters.")
    if value.lower() in _COMMON:
        raise ValueError("That password is too easy to guess. Choose another one.")
    return value


def _new_code() -> str:
    return "-".join(secrets.token_hex(2).upper() for _ in range(5))


def register(username, password, name="") -> tuple[int, str]:
    """Create a user with starter categories and a cash account. Returns (id, recovery code)."""
    username, code = _username(username), _new_code()
    hashes = _hash(_password(password)), _hash(code)
    with db.connect():
        if db.rows("SELECT 1 FROM users WHERE username = ?", username):
            raise ValueError("That username is taken.")
        user = db.run("INSERT INTO users (username, name, password, recovery) VALUES (?,?,?,?)",
                      username, rules.clean_name(name or username), *hashes)
        with db.as_user(user):
            for kind, items in rules.DEFAULT_CATEGORIES.items():
                for item in items:
                    db.add_category(kind, *item)
            db.add_account("Cash", "cash")
    return user, code


def check_invite(code, invite: str, client="") -> None:
    """Online, only people who were given the code can create an account."""
    key = f"{client}/invite code"
    _guard(key)
    if not hmac.compare_digest(str(code or "").strip().upper().encode(), invite.encode()):
        _failed(key, "Wrong invite code. Ask the person who runs this PennyWise.")


def login(username, password, client="") -> int:
    username = str(username or "").strip().lower()
    key = f"{client}/{username}"
    _guard(key)
    found = db.rows("SELECT id, password FROM users WHERE username = ?", username)
    if not _matches(password, found[0]["password"] if found else _DUMMY) or not found:
        _failed(key, "Wrong username or password.")
    _failures.pop(key, None)
    return found[0]["id"]


def recover(username, code, password, client="") -> str:
    """Set a new password with the recovery code. Returns the next code."""
    username = str(username or "").strip().lower()
    key, new = f"{client}/{username}", _new_code()
    _password(password)
    _guard(key)
    found = db.rows("SELECT id, recovery FROM users WHERE username = ?", username)
    if not _matches(str(code or "").strip().upper(), found[0]["recovery"] if found else _DUMMY) or not found:
        _failed(key, "Wrong username or recovery code.")
    with db.connect():
        db.run("UPDATE users SET password = ?, recovery = ?, pin = NULL WHERE id = ?",
               _hash(password), _hash(new), found[0]["id"])
        db.run("DELETE FROM sessions WHERE user_id = ?", found[0]["id"])
    return new


# ---------- sessions ----------

def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now(days=0) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def start_session(user: int) -> str:
    token = secrets.token_urlsafe(32)
    with db.connect():
        db.run("DELETE FROM sessions WHERE expires < ?", _now())
        db.run("INSERT INTO sessions (token, user_id, expires) VALUES (?,?,?)", _key(token), user, _now(SESSION_DAYS))
    return token


def find_session(token: str | None):
    found = db.rows("""SELECT s.token, s.locked, u.* FROM sessions s JOIN users u ON u.id = s.user_id
                       WHERE s.token = ? AND s.expires > ?""", _key(token or ""), _now())
    return found[0] if found else None


def end_session(token: str | None) -> None:
    db.run("DELETE FROM sessions WHERE token = ?", _key(token or ""))


def lock(token: str) -> None:
    db.run("UPDATE sessions SET locked = 1 WHERE token = ? AND user_id IN (SELECT id FROM users WHERE pin IS NOT NULL)",
           _key(token))


def unlock(token: str, pin) -> None:
    """Wrong PINs are counted in the database; the fifth one logs this session out."""
    session = find_session(token)
    if session is None:
        raise PermissionError("Please log in.")
    if session["pin"] and not _matches(pin, session["pin"]):
        with db.connect():
            db.run("UPDATE sessions SET pin_failures = pin_failures + 1 WHERE token = ?", session["token"])
            db.run("DELETE FROM sessions WHERE token = ? AND pin_failures >= ?", session["token"], MAX_FAILURES)
        raise ValueError("Wrong PIN.")
    db.run("UPDATE sessions SET locked = 0, pin_failures = 0 WHERE token = ?", session["token"])


# ---------- the logged-in user's own settings ----------

def _me():
    return db.rows("SELECT * FROM users WHERE id = ?", db.uid())[0]


def profile() -> dict:
    me = _me()
    return {"username": me["username"], "name": me["name"], "currency": me["currency"],
            "symbol": rules.CURRENCIES[me["currency"]], "has_pin": bool(me["pin"]), "onboarded": bool(me["onboarded"])}


def update_profile(name=None, currency=None, onboarded=None) -> dict:
    with db.connect():
        me = _me()
        db.run("UPDATE users SET name = ?, currency = ?, onboarded = ? WHERE id = ?",
               rules.clean_name(me["name"] if name is None else name),
               rules.clean_choice("Currency", currency or me["currency"], rules.CURRENCIES),
               me["onboarded"] if onboarded is None else bool(onboarded), me["id"])
        return profile()


def check_password(password) -> None:
    key = f"user/{db.uid()}"
    _guard(key)
    if not _matches(password, _me()["password"]):
        _failed(key, "Wrong password.")


def change_password(old, new, token=None) -> dict:
    """Also logs out every other browser."""
    check_password(old)
    with db.connect():
        db.run("UPDATE users SET password = ? WHERE id = ?", _hash(_password(new)), db.uid())
        db.run("DELETE FROM sessions WHERE user_id = ? AND token <> ?", db.uid(), _key(token or ""))
    return {"ok": True}


def set_pin(password, pin="") -> dict:
    """Set a 4 to 6 digit PIN, or remove it with an empty one."""
    check_password(password)
    if pin and not re.fullmatch(r"[0-9]{4,6}", str(pin)):
        raise ValueError("PIN must be 4 to 6 digits.")
    db.run("UPDATE users SET pin = ? WHERE id = ?", _hash(str(pin)) if pin else None, db.uid())
    return profile()


def delete_user(password) -> dict:
    """Permanently delete this user and everything they own."""
    check_password(password)
    with db.connect():
        user = db.uid()
        # Children first: these tables point at each other without cascading.
        for table in ("transactions", "transfers", "recurring", "budgets", "receipts"):
            db.run(f"DELETE FROM {table} WHERE user_id = ?", user)
        db.run("DELETE FROM users WHERE id = ?", user)
        db.run("DELETE FROM groups WHERE id NOT IN (SELECT group_id FROM members WHERE user_id IS NOT NULL)")
    return {"ok": True}
