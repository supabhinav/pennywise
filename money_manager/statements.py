"""Statements and bank messages in: CSV, Excel, PDF and pasted SMS become rows to review.

Nothing here saves anything until import_rows. Layouts differ between banks, so whatever is
uncertain gets a warning for the person to check instead of a silent guess.
"""

import base64
import binascii
import csv
import io
import re
from collections import Counter
from datetime import date, datetime

from . import db, insights, rules
from .db import rows, uid
from .files import MONTH, MONTHS, amount_of, find_date

MAX_FILE = 5 * 1024 * 1024
MAX_IMPORT = 2000
MAX_PAGES = 100
MAX_TEXT = 200_000

OWN_TRANSFER = "Between your own accounts?"
UNSURE = "Check: in or out?"


def _review(items: list[dict], skipped: int = 0) -> dict:
    """Add a category to each row, and untick rows that look saved already."""
    if len(items) > MAX_IMPORT:
        raise ValueError(f"Import at most {MAX_IMPORT} rows at a time.")
    result, seen, refs = [], Counter(), set()
    with db.connect():
        for item in items:
            note = " ".join(item["note"].split())[:rules.MAX_NOTE]
            key = (item["type"], round(item["amount"] * 100), item["date"])
            saved = rows("SELECT COUNT(*) FROM transactions WHERE user_id = ? AND type = ? AND paise = ? AND date = ?",
                         uid(), *key)[0][0]
            ref, warning = item.get("ref"), item.get("warning", "")
            # Two equal payments on one day are normal, so only as many as are saved count as duplicates.
            if seen[key] < saved or ref in refs:
                warning = "Possible duplicate"
            seen[key] += 1
            if ref:
                refs.add(ref)
            result.append({
                "date": item["date"], "type": item["type"], "amount": float(round(item["amount"], 2)), "note": note,
                "category": insights.suggest_category(note, item["type"])["category"] or "other",
                "method": item.get("method") or ("upi" if re.search(r"\bupi\b", note, re.I) else "bank transfer"),
                "warning": warning, "use": warning not in ("Possible duplicate", OWN_TRANSFER)})
    return {"rows": result, "skipped": skipped}


# ---------- files ----------

def read_statement(data, password="") -> dict:
    """Read a statement file. Its kind is decided from its bytes, not its name."""
    try:
        raw = base64.b64decode(str(data or ""), validate=True)
    except binascii.Error:
        raise ValueError("That is not a valid file.") from None
    if not raw or len(raw) > MAX_FILE:
        raise ValueError("The file must be smaller than 5 MB and not empty.")
    if b"%PDF-" in raw[:1024]:
        return read_pages(_pdf_pages(raw, str(password or "")))
    if raw.startswith(b"PK"):
        return read_table(_excel_table(raw))
    if raw.startswith(b"\xd0\xcf\x11\xe0"):
        raise ValueError("That is an old or password-protected Excel file. Open it in Excel, save it as CSV, and choose that.")
    for encoding in ("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "cp1252", "latin-1"):
        try:
            return read_table(_csv_table(raw.decode(encoding)))
        except UnicodeDecodeError:
            continue


def _csv_table(text: str) -> list[list[str]]:
    try:
        delimiter = csv.Sniffer().sniff(text[:5000], ",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    try:
        return [[c.strip() for c in line] for line in csv.reader(io.StringIO(text), delimiter=delimiter)]
    except csv.Error:
        raise ValueError("That file could not be read as CSV.") from None


def _excel_table(raw: bytes) -> list[list[str]]:
    from openpyxl import load_workbook

    try:
        sheet = load_workbook(io.BytesIO(raw), read_only=True, data_only=True).worksheets[0]
        sheet.reset_dimensions()
        lines = sheet.iter_rows(max_row=MAX_IMPORT + 200, max_col=40, values_only=True)
        return [["" if c is None else str(c).strip() for c in line] for line in lines]
    except Exception:  # a damaged file can fail in many ways inside the library
        raise ValueError("That Excel file could not be read. Save it as CSV and choose that.") from None


_COLUMNS = {
    "date": r"^(?!.*value).*date", "note": r"narration|description|particular|details|remark|note|merchant",
    "out": r"debit|withdraw|paid out", "in": r"credit(?! card)|deposit|paid in", "amount": r"amount|^value$",
    "kind": r"type|cr ?/ ?dr|dr ?/ ?cr"}


def _cell_date(text: str) -> str | None:
    if found := find_date(text):
        return found
    try:
        return datetime.fromisoformat(text.strip()).date().isoformat()
    except ValueError:
        return None


def read_table(table: list[list[str]]) -> dict:
    """Rows from a CSV or Excel statement."""
    for header, line in enumerate(table[:40]):  # banks put address lines before the header
        columns = {}
        for name, pattern in _COLUMNS.items():
            for i, cell in enumerate(line):
                if i not in columns.values() and re.search(pattern, cell, re.I):
                    columns[name] = i
                    break
        if "date" in columns and ("amount" in columns or {"in", "out"} & set(columns)):
            break
    else:
        raise ValueError("No header row with a date and an amount was found in that file.")
    items, skipped, today = [], 0, rules.today().isoformat()
    for line in table[header + 1:]:
        cell = lambda name: line[columns[name]] if name in columns and columns[name] < len(line) else ""
        day, paid, got = _cell_date(cell("date")), amount_of(cell("out")), amount_of(cell("in"))
        if not paid and not got and (value := amount_of(cell("amount"))):
            kind = cell("kind").lower() + " " + cell("amount").lower()
            incoming = bool(re.search(r"\bcr|credit|income|deposit", kind)) if re.search(r"[cd]r|credit|debit|income|expense|deposit|withdraw", kind) else value > 0
            paid, got = (None, abs(value)) if incoming else (abs(value), None)
        amount = paid or got
        if not day or day > today or not amount or amount < 0:
            skipped += any(line)
            continue
        items.append({"date": day, "type": "expense" if paid else "income", "amount": amount, "note": cell("note")})
    return _review(items, skipped)


# ---------- PDF ----------

def _pdf_pages(raw: bytes, password: str) -> list[str]:
    """Text of each page, with spaces that keep the columns in place. The password is not stored."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(raw))
        locked = reader.is_encrypted and not reader.decrypt(password)
    except Exception:
        raise ValueError("That PDF could not be opened. It may be damaged.") from None
    if locked:
        raise ValueError("Wrong password for this PDF." if password else "This PDF needs its password.")
    try:
        if len(reader.pages) > MAX_PAGES:
            raise OverflowError
        pages = [page.extract_text(extraction_mode="layout").replace("\0", " ") for page in reader.pages]
    except OverflowError:
        raise ValueError(f"The PDF has more than {MAX_PAGES} pages. Download a shorter period.") from None
    except Exception:
        raise ValueError("The text in that PDF could not be read. Try a CSV or Excel statement.") from None
    if not any(p.strip() for p in pages):
        raise ValueError("That PDF is a scanned picture without text. Download the statement again as PDF, CSV or Excel.")
    return pages


_SHORT_DATE = re.compile(rf"(\d{{1,2}})[ -]?({MONTH})\b", re.I)
_START = re.compile(r"\s*(?:\d{1,5}[.)]?\s+)?(?=\S)")
_FIGURE = re.compile(r"(?<![\w.,/:*-])(?P<sign>[+-]\s?)?(?P<mark>₹|rs\.?|inr)?\s?(?P<sign2>[+-])?(?P<value>\d[\d,]*(?P<cents>\.\d{1,2})?)"
                     r"(?![\w,/:%-]|\.\d)(?:\s?\(?(?P<side>cr|dr)\b\.?\)?)?", re.I)
_OUT = re.compile(r"\b(?:paid to|sent to|money sent|transferred? to|debit(?:ed)?|dr|withdrawal|payment to|purchase)\b", re.I)
_IN = re.compile(r"\b(?:received from|money received|credit(?:ed)?(?! card)|cr|deposit|refund|cashback|salary|interest)\b", re.I)
_BALANCE_LINE = re.compile(r"\b(?:opening|closing) balance\b|\bb/f\b|brought forward|carried forward", re.I)
_FOOTER = re.compile(r"page\s*(?:no\W*)?\d|\bstatement\b|\btotal\b|generated|registered office|customer care|\bdisclaimer\b|"
                     r"this is an? |end of|contact us|https?:|www\.", re.I)
_APP_PARTY = re.compile(r"(?:paid|sent|money sent|transferred?|payment) to\s+(.+)|(?:money )?received from\s+(.+)|(self transfer to .+)", re.I)


def _figures(line: str) -> list[dict]:
    """Money in a line: it has a currency sign or two decimals, so plain numbers such as references stay out."""
    found = []
    for m in _FIGURE.finditer(line):
        if m["mark"] or m["cents"] and len(m["cents"]) == 3:
            sign = (m["sign"] or m["sign2"] or "").strip()
            found.append({"value": amount_of(m["value"]), "sign": sign, "side": (m["side"] or "").lower(),
                          "at": (m.start("value") + m.end("value")) / 2, "span": m.span()})
    return found


def _row_date(line: str, last_day: date) -> tuple[str, int] | None:
    """The date a row starts with, and where it ends. Some apps leave out the year."""
    start = _START.match(line)
    for begin in {start.end(), len(line) - len(line.lstrip())} if start else ():
        found = find_date(line, begin)
        if found:
            return found
        if m := _SHORT_DATE.match(line, begin):
            for year in (last_day.year, last_day.year - 1):
                try:
                    day = date(year, MONTHS[m[2][:3].lower()], int(m[1]))
                except ValueError:
                    continue
                if day <= last_day:
                    return day.isoformat(), m.end()
    return None


def _header(line: str) -> dict | None:
    """Where the money columns are, if this line is a table header."""
    if not re.search(r"\bdate\b", line, re.I) or _figures(line):
        return None
    columns = {}
    for name, pattern in (("out", r"withdrawals?|debits?|\bdr\b"), ("in", r"deposits?|credits?(?! card)|\bcr\b"),
                          ("balance", r"balance"), ("amount", r"amount")):
        found = list(re.finditer(pattern, line, re.I))
        if found:
            columns[name] = (found[-1].start() + found[-1].end()) / 2
    return columns if columns else None


def read_pages(pages: list[str]) -> dict:
    """Rows from the text of a PDF statement. A row begins at each line that starts with a date."""
    today, everything = rules.today(), "\n".join(pages)[:2_000_000]
    # Rows without a year belong to the statement's last full date.
    known = [d for m in re.finditer(r"\d{1,2}\s*[A-Za-z]{3,9}\W{1,3}\d{2,4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", everything)
             if (d := find_date(m[0])) and d <= today.isoformat()]
    last_day = date.fromisoformat(max(known)) if known else today
    if not re.search(rf"\b{last_day.year}\b|\b{last_day.year % 100}\b", everything):
        last_day = today

    blocks, columns, opening = [], {}, None
    for page in pages:
        block = None
        for line in page.splitlines():
            if not line.strip():
                continue
            if header := _header(line):
                columns, block = header, None
                continue
            figures, start = _figures(line), _row_date(line, last_day)
            if _BALANCE_LINE.search(line):
                if figures and opening is None and not blocks:
                    opening = figures[-1]["value"]
                block = None
            elif start:
                block = {"date": start[0], "lines": [line], "from": start[1], "figures": figures, "columns": columns}
                blocks.append(block)
            elif block:
                if _FOOTER.search(line) or len(block["lines"]) > 5 or figures and block["figures"]:
                    block = None
                    continue
                block["lines"].append(line)
                block["figures"] = block["figures"] or figures
    for b in blocks:  # some fonts lose the ₹ sign, leaving a bare number at the end of the line
        if not b["figures"] and "amount" in b["columns"] and (m := re.search(r"(?<=\s)([+-]?)\s?(\d[\d,]*)\s*$", b["lines"][0])):
            b["figures"] = [{"value": amount_of(m[2]), "sign": m[1], "side": "", "at": m.end(), "span": m.span()}]

    skipped = sum(not b["figures"] or b["date"] > today.isoformat() for b in blocks)
    blocks = [b for b in blocks if b["figures"] and b["date"] <= today.isoformat()]
    if not blocks:
        raise ValueError("No transactions were found in that PDF. Try a CSV or Excel statement from the same bank.")
    _use_balances(blocks, opening)
    by_upi_app = bool(re.search(r"phonepe|google pay|gpay|paytm|\bbhim\b", everything, re.I))
    items = []
    for b in blocks:
        item = _pdf_item(b)
        if item is None:
            skipped += 1
            continue
        if by_upi_app and _APP_PARTY.search(" ".join(b["lines"])):
            item["method"] = "upi"
        items.append(item)
    return _review(items, skipped)


def _use_balances(blocks: list[dict], opening) -> None:
    """A running balance proves which way money went, whatever the columns are called."""
    def moves(order):
        found, before = {}, opening
        for b in order:
            if len(b["figures"]) < 2:
                continue
            balance = b["figures"][-1]
            after = -balance["value"] if balance["side"] == "dr" or balance["sign"] == "-" else balance["value"]
            if before is not None:
                for f in b["figures"][:-1]:
                    if f["value"] and abs(after - before) == f["value"]:
                        found[id(b)] = (f, after > before)
            before = after
        return found

    best = max(moves(blocks), moves(blocks[::-1]), key=len)
    proven = len(best) >= max(1, len(blocks) // 2)
    for b in blocks:
        b["move"] = best.get(id(b)) if proven else None
        b["has_balance"] = len(b["figures"]) > 1 and ("balance" in b["columns"] or proven)


def _pdf_item(b: dict) -> dict | None:
    text, columns = " ".join(" ".join(b["lines"]).split()), b["columns"]
    if re.search(r"\b(?:failed|declined)\b", text, re.I):
        return None
    candidates = [f for f in (b["figures"][:-1] if b["has_balance"] else b["figures"]) if f["value"]]
    if not candidates:
        return None
    figure, incoming = b["move"] or (candidates[0] if b["has_balance"] else candidates[-1], None)
    if incoming is None and figure["side"]:
        incoming = figure["side"] == "cr"
    if incoming is None and {"in", "out"} <= set(columns):
        incoming = abs(figure["at"] - columns["in"]) < abs(figure["at"] - columns["out"])
    if incoming is None and figure["sign"]:
        incoming = figure["sign"] == "+"
    if incoming is None:
        out, into = _OUT.search(text), _IN.search(text)
        if out or into:
            incoming = not out or bool(into and into.start() < out.start())
    first = b["lines"][0]
    for f in reversed(_figures(first)):
        first = first[:f["span"][0]] + " " + first[f["span"][1]:]
    note = " ".join([first[b["from"]:], *b["lines"][1:]])
    warning = "" if incoming is not None else UNSURE
    if party := _APP_PARTY.search(first):
        note = next(g for g in party.groups() if g)
        note = re.split(r"\s{2,}|\s+(?:debit|credit)\b|\s+tag:|\s[+-]\s*$", note.strip(), flags=re.I)[0]
    else:
        note = re.sub(r"^[\s,]*(?:\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]m)?)?", "", note, flags=re.I)
        note = re.sub(rf"\b\d{{1,2}}[-/ ](?:\d{{1,2}}|{MONTH})[-/ ,]+\d{{2,4}}\b", " ", note, flags=re.I)  # value date
        note = re.sub(r"\s+(?:debit|credit|dr|cr)\s*$", "", note.rstrip(), flags=re.I)
    if re.search(r"\bself transfer\b", text, re.I):
        warning = OWN_TRANSFER
    return {"date": b["date"], "type": "income" if incoming else "expense", "amount": figure["value"],
            "note": note.strip(" -|,"), "warning": warning}


# ---------- bank SMS ----------

_SMS_MONEY = re.compile(r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*(?:\.\d{1,2})?)", re.I)
_SMS_PLAIN = re.compile(r"\b(?:debited|credited)\s+(?:by|for|with)\s+(\d[\d,]*(?:\.\d{1,2})?)", re.I)
_SMS_VERB = re.compile(r"\b(?:(debited|sent|spent|paid|withdrawn|deducted|purchase)|(credited|received|deposited|refunded))\b", re.I)
_SMS_IGNORE = re.compile(r"\botp\b|one.time password|\brequest(?:ed|s)?\b|will be (?:auto.?)?(?:debited|deducted)|\b(?:failed|declined|unsuccessful)\b|"
                         r"\bdue (?:on|date)\b|pre-?approved|\boffer\b|received (?:towards|for|on) your .{0,30}card", re.I)
_END = r"(?=\s+(?:on|ref\w*|upi|via|dated|avl|avbl|not you|if not|dt|at \d)\b|\s*[;(\n]|\.(?:\s|$|upi|ref|not)|,\s|\s*$)"
_NOT_PARTY = re.compile(r"^(?:your|a/?c\b|acct?\b|account|x+\d|\*|\d+$)|\ba/?c\b|\bacct\b|\bcard\b", re.I)


def _sms_party(text: str, incoming: bool) -> str:
    text = re.split(r"\b(?:to dispute|not you|if not|call \+?\d|sms block)", text, maxsplit=1, flags=re.I)[0]  # helpline advice
    patterns = [r"\bfrom\s+(?:vpa\s+)?(.+?)", r"\bby\s+(?!rs|inr|₹|\d)(.+?)"] if incoming else \
        [r"\b(?:to|towards)\s+(?:vpa\s+)?(.+?)", r"\bat\s+(.+?)", r"\bfor\s+(?!rs|inr|₹|\d)(.+?)"]
    for pattern in patterns:
        for m in re.finditer(pattern + _END, text, re.I):
            if not _NOT_PARTY.search(m[1]) and re.search(r"[A-Za-z]{2}", m[1]):
                return m[1]
    if m := re.search(r";\s*([^;.\n]+?)\s+credited", text, re.I):  # "debited for Rs 240; ZOMATO credited"
        return m[1]
    if m := re.search(r"\bupi/(?:p2[am]/)?\d+/([^/\n.]+)", text, re.I):
        return m[1]
    return ""


def _split_messages(text: str) -> list[str]:
    """Messages are separated by empty lines, or by the next line that itself reports a payment."""
    complete = lambda part: _SMS_VERB.search(part) and (_SMS_MONEY.search(part) or _SMS_PLAIN.search(part))
    messages = []
    for chunk in re.split(r"\n\s*\n", text):
        current = ""
        for line in chunk.splitlines():
            if complete(line) and complete(current):
                messages.append(current)
                current = ""
            current += line.strip() + "\n"
        messages.append(current)
    return [m for m in messages if m.strip()]


def read_messages(text) -> dict:
    """Read pasted bank SMS. Codes, payment requests, reminders and failed payments are left out."""
    text = str(text or "").replace("\r", "")
    if len(text) > MAX_TEXT:
        raise ValueError("Paste fewer messages at a time.")
    items, skipped, today = [], 0, rules.today().isoformat()
    for message in _split_messages(text):
        verb = _SMS_VERB.search(message)
        money = next((m for m in _SMS_MONEY.finditer(message)
                      if not re.search(r"\b(?:bal\w*|limit|lmt)\W*(?:is\W*)?$", message[:m.start()], re.I)), None) or _SMS_PLAIN.search(message)
        value = amount_of(money[1]) if money else None
        day = find_date(message)
        if not verb or not value or _SMS_IGNORE.search(message) or day and day > today:
            skipped += 1
            continue
        incoming, ref = bool(verb[2]), re.search(r"(?<!\d)\d{12}(?!\d)", message)
        party = _sms_party(message, incoming).strip(" .,-")
        upi = bool(re.search(r"\bupi\b|\bvpa\b|\w@[a-z]", message, re.I))
        cash, card = re.search(r"\batm\b|withdrawn", message, re.I), re.search(r"\bcredit card\b|\bspent\b", message, re.I)
        items.append({
            "date": day or today, "type": "income" if incoming else "expense", "amount": value,
            "note": party or ("Cash withdrawal" if cash else "Bank message"), "ref": ref and ref[0],
            "method": "upi" if upi else "credit card" if card else "bank transfer",
            "warning": OWN_TRANSFER if cash and not incoming else "" if day else "No date found, so today is used"})
    if not items:
        raise ValueError("No payments were found in that text. Paste the full messages from your bank.")
    return _review(items, skipped)


# ---------- saving ----------

def import_rows(rows, account_id=None) -> dict:
    """Save reviewed rows: all of them, or none if any is wrong."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_IMPORT:
        raise ValueError(f"Choose 1 to {MAX_IMPORT} rows.")
    with db.connect():
        for i, r in enumerate(rows, 1):
            try:
                db.add_transaction(r["type"], r["amount"], r["category"], r.get("note", ""), r["date"], account_id,
                                   r.get("method") or "bank transfer")
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                raise ValueError(f"Row {i}: {error}") from None
    return {"saved": len(rows)}
