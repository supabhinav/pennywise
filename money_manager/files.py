"""Files in and out: receipts, exports and backups. Statements are in statements.py."""

import base64
import binascii
import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import auth, db, insights, planning, rules
from .db import owned, rows, run, uid

MAX_IMAGE = 5 * 1024 * 1024
IMAGE_TYPES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"RIFF", "image/webp"))

# ---------- dates and amounts as people write them ----------

MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
MONTH = ("(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
         "oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE = re.compile(
    r"(?<!\d)(?:(?P<y>\d{4})[-/.](?P<m>\d{1,2})[-/.](?P<d>\d{1,2})|(?P<d2>\d{1,2})[-/. ](?P<m2>\d{1,2})[-/., ]+(?P<y2>\d{4}|\d{2}))(?!\d)"
    rf"|(?<!\d)(?P<d3>\d{{1,2}})[-/., ]*(?P<m3>{MONTH})[-/.,' ]*(?P<y3>\d{{4}}|\d{{2}})(?![\d:])"
    rf"|\b(?P<m4>{MONTH})\.? (?P<d4>\d{{1,2}}),? (?P<y4>\d{{4}})(?!\d)", re.I)


def find_date(text: str, at: int | None = None):
    """The first real date in the text, read day first as in India.

    With `at`, only a date at exactly that position counts, and its end is returned too.
    """
    for m in _DATE.finditer(text) if at is None else filter(None, [_DATE.match(text, at)]):
        g = m.groupdict()
        day, month, year = next((g["d" + n], g["m" + n], g["y" + n]) for n in ("", "2", "3", "4") if g["d" + n])
        try:
            month = int(month) if month.isdigit() else MONTHS[month[:3].lower()]
            found = date(int(year) + (2000 if len(year) == 2 else 0), month, int(day)).isoformat()
        except ValueError:
            continue
        return found if at is None else (found, m.end())
    return None


def amount_of(text) -> Decimal | None:
    try:
        value = Decimal(re.sub(r"(?i)[₹,\s]|rs\.?|inr|cr$|dr$", "", str(text or "")))
        return value if value.is_finite() else None
    except InvalidOperation:
        return None


# ---------- receipts ----------

_PRICE = re.compile(r"(?<![\d.,])\d[\d,]*(?:\.\d{1,2})?(?![\d%]|[.,]\d)")


def read_receipt(text) -> dict:
    """Pick out the total, date and shop from OCR text. Everything is a suggestion to check."""
    lines = [" ".join(line.split()) for line in str(text or "")[:20000].splitlines()]
    lines = [line for line in lines if line]
    amount = None
    for pattern in (r"grand\s*total|amount\s*(?:payable|due|paid)|net\s*(?:amount|total|payable)|total\s*(?:amount|payable)",
                    r"(?<!sub)(?<!sub )(?<!sub-)\btotal\b"):
        for line, following in zip(lines, [*lines[1:], ""]):
            if m := re.search(pattern, line, re.I):
                prices = _PRICE.findall(line[m.end():]) or _PRICE.findall(following)
                if prices:
                    amount = amount_of(prices[-1])  # the last matching line wins: totals come at the end
        if amount:
            break
    if not amount:
        prices = [amount_of(p) for line in lines for p in _PRICE.findall(line) if "." in p]
        amount = max((p for p in prices if p), default=None)
    day = find_date("\n".join(lines))
    shop = next((line for line in lines[:6] if len(re.findall(r"[^\W\d_]", line)) >= 4
                 and not re.search(r"invoice|receipt|bill|gst|date|phone|tel|welcome", line, re.I)), "")
    return {"amount": float(amount) if amount and 0 < amount <= rules.MAX_AMOUNT else None,
            "date": day if day and day <= rules.today().isoformat() else None, "note": shop[:60],
            "category": insights.suggest_category(" ".join(lines)[:2000] if not shop else shop)["category"]
            or insights.suggest_category(" ".join(lines)[:2000])["category"]}


def save_receipt(data) -> dict:
    """Store a photo. The type is decided from its bytes, not from what the browser claims."""
    try:
        raw = base64.b64decode(str(data or ""), validate=True)
    except binascii.Error:
        raise ValueError("That is not a valid image.") from None
    if len(raw) > MAX_IMAGE:
        raise ValueError("The photo must be smaller than 5 MB.")
    mime = next((mime for start, mime in IMAGE_TYPES if raw.startswith(start)), None)
    if mime is None or mime == "image/webp" and raw[8:12] != b"WEBP":
        raise ValueError("Use a JPG, PNG or WebP photo.")
    return {"id": run("INSERT INTO receipts (user_id, mime, data) VALUES (?,?,?)", uid(), mime, raw)}


def get_receipt(id) -> tuple[str, bytes]:
    row = owned("receipts", id)
    return row["mime"], row["data"]


# ---------- exports ----------

HEADERS = ("Date", "Type", "Category", "Description", "Account", "Method", "Amount", "GST", "Original amount")


def _safe(text: str) -> str:
    """A leading quote stops spreadsheets from running a note as a formula."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _export_rows(start, end):
    start, end = db._period(start, end)
    for t in rows(f"{db._SELECT} WHERE t.user_id = ? AND t.date BETWEEN ? AND ? ORDER BY t.date, t.id", uid(), start, end):
        yield (t["date"], t["type"], _safe(t["category"]), _safe(t["note"]), _safe(t["account"]), t["method"],
               t["paise"] / 100, t["gst"] / 100, _safe(t["original"]))


def export_csv(start=None, end=None) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEADERS)
    writer.writerows((*r[:6], f"{r[6]:.2f}", f"{r[7]:.2f}", r[8]) for r in _export_rows(start, end))
    return ("\ufeff" + out.getvalue()).encode()


def export_xlsx(start=None, end=None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    sheet, data = book.active, insights.report("custom", start=start, end=end)
    sheet.title = "Summary"
    lines = [("From", data["start"]), ("To", data["end"]), ("Income", data["income"]), ("Expenses", data["expense"]),
             ("Saved", data["balance"]), ("GST paid", data["gst_paid"]), ("GST collected", data["gst_collected"]),
             (), ("Expense category", "Amount")]
    for line in [*lines, *((_safe(k), v) for k, v in data["expense_by_category"].items())]:
        sheet.append(line)
    items = book.create_sheet("Transactions")
    items.append(HEADERS)
    for r in _export_rows(start, end):
        items.append(r)
    items.freeze_panes = "A2"
    items.auto_filter.ref = items.dimensions
    for cell in (*items[1], *sheet[9], *(r[0] for r in sheet["A1:A7"])):
        cell.font = Font(bold=True)
    for page, columns in ((sheet, "AB"), (items, "ABCDEFGHI")):
        for letter in columns:
            page.column_dimensions[letter].width = 34 if letter == "D" else 18
    for row in items.iter_rows(min_row=2, min_col=7, max_col=8):
        for cell in row:
            cell.number_format = "#,##0.00"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _pdf_fonts() -> tuple[str, str, bool]:
    """Arial has the ₹ sign and most scripts' punctuation; Helvetica is the fallback."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    folder = Path("C:/Windows/Fonts")
    if (folder / "arial.ttf").exists() and (folder / "arialbd.ttf").exists():
        pdfmetrics.registerFont(TTFont("Body", str(folder / "arial.ttf")))
        pdfmetrics.registerFont(TTFont("Body-Bold", str(folder / "arialbd.ttf")))
        return "Body", "Body-Bold", True
    return "Helvetica", "Helvetica-Bold", False


def export_pdf(start=None, end=None) -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    body, bold, has_rupee = _pdf_fonts()
    format_money, data, me = planning._money(), insights.report("custom", start=start, end=end), auth.profile()
    money = format_money if has_rupee else lambda a: format_money(a).replace("₹", "Rs. ").replace("€", "EUR ")
    text = ParagraphStyle("text", fontName=body, fontSize=8.5, leading=11)
    title = ParagraphStyle("title", fontName=bold, fontSize=17, leading=22)
    head = ParagraphStyle("head", fontName=bold, fontSize=11, leading=18, spaceBefore=10)

    def table(lines, widths, numbers):
        result = Table(lines, colWidths=widths, repeatRows=1, hAlign="LEFT")
        result.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), body), ("FONTNAME", (0, 0), (-1, 0), bold), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#dddddd")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f2f2f2")), ("ALIGN", (numbers, 0), (-1, -1), "RIGHT")]))
        return result

    story = [
        Paragraph("PennyWise report", title),
        Paragraph(escape(f"{me['name']} · {data['start']} to {data['end']}"), text), Spacer(1, 10),
        table([["Income", "Expenses", "Saved", "GST paid"],
               [money(data[k]) for k in ("income", "expense", "balance", "gst_paid")]], [125] * 4, 0),
        Paragraph("Spending by category", head),
        table([["Category", "Amount", "Share"], *(
            [Paragraph(escape(k), text), money(v), f"{100 * v / data['expense']:.0f}%"]
            for k, v in data["expense_by_category"].items())], [250, 150, 100], 1),
        Paragraph("Transactions", head),
        table([["Date", "Category", "Description", "Account", "Amount"], *(
            [r[0], Paragraph(escape(r[2]), text), Paragraph(escape(r[3].lstrip("'")), text), Paragraph(escape(r[4]), text),
             ("+" if r[1] == "income" else "-") + money(r[6])] for r in _export_rows(start, end))],
            [60, 85, 185, 85, 85], 4)]
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=A4, leftMargin=45, rightMargin=45, topMargin=45, bottomMargin=45,
                      title="PennyWise report", author="PennyWise").build(story)
    return out.getvalue()


# ---------- backup and restore ----------

# Parents before children. Each value lists the columns that point at another table's id.
_TABLES = {
    "accounts": {}, "categories": {}, "receipts": {}, "recurring": {"account_id": "accounts"},
    "transactions": {"account_id": "accounts", "receipt_id": "receipts", "recurring_id": "recurring"},
    "transfers": {"from_id": "accounts", "to_id": "accounts"}, "budgets": {}, "goals": {},
    "goal_entries": {"goal_id": "goals"}, "notes": {}}


def backup() -> dict:
    """All of this user's own data. Shared groups and passwords are not included."""
    tables = {}
    with db.connect():
        for name in _TABLES:
            where = "goal_id IN (SELECT id FROM goals WHERE user_id = ?)" if name == "goal_entries" else "user_id = ?"
            tables[name] = [{k: base64.b64encode(r[k]).decode() if isinstance(r[k], bytes) else r[k]
                             for k in r.keys() if k != "user_id"} for r in rows(f"SELECT * FROM {name} WHERE {where}", uid())]
        return {"app": "pennywise", "version": 1, "date": rules.today().isoformat(),
                "currency": auth.profile()["currency"], "tables": tables}


def _check_restored(name: str, row: dict) -> None:
    """The file may have been edited, so check what the database's own rules do not."""
    whole = {"paise", "gst", "opening", "target", "principal", "credit_limit", "day", "due_day", "paid", "payments",
             "auto", "active", "archived", "carry"}
    for key, value in row.items():
        if value is not None and (type(value) is not int if key in whole else not isinstance(value, (str, int, bytes))):
            raise ValueError(f"{key} is not valid")
        if key in whole and value is not None and abs(value) > 10**13:
            raise ValueError(f"{key} is too large")
        if key in ("date", "next_date", "since", "deadline") and value is not None:
            rules.clean_date(value, allow_future=True)
    choices = {"accounts": ("kind", rules.ACCOUNT_KINDS), "transactions": ("method", rules.METHODS),
               "recurring": ("frequency", planning.FREQUENCIES), "budgets": ("period", db.BUDGET_PERIODS),
               "notes": ("kind", ("log", "plan"))}
    if name in choices:
        rules.clean_choice(name, row.get(choices[name][0]), choices[name][1])
    if name == "categories":
        db._category_values(row["name"], row["icon"], row["color"])
    if name == "receipts" and row.get("mime") not in dict(map(reversed, IMAGE_TYPES)):
        raise ValueError("receipt type is not valid")
    if name == "recurring":
        rules.clean_int(row["day"], "Day", 1, 31)
        if row.get("principal"):
            rate = Decimal(row["rate"])
            if not rate.is_finite() or not 0 <= rate <= 100 or not row["payments"]:
                raise ValueError("loan is not valid")


def restore(data, password) -> dict:
    """Replace all of this user's own data with a backup. If anything is wrong, nothing changes."""
    auth.check_password(password)
    if not isinstance(data, dict) or data.get("app") != "pennywise" or data.get("version") != 1 \
            or not isinstance(data.get("tables"), dict):
        raise ValueError("That is not a PennyWise backup file.")
    count = 0
    with db.connect() as con:
        for name in reversed(_TABLES):
            if name != "goal_entries":  # goals take their entries with them
                run(f"DELETE FROM {name} WHERE user_id = ?", uid())
        ids = {name: {} for name in _TABLES}
        try:
            for name, links in _TABLES.items():
                columns = {r["name"] for r in con.execute(f"PRAGMA table_info({name})")} - {"id", "user_id"}
                for item in data["tables"].get(name, []):
                    row = {k: v for k, v in item.items() if k in columns}
                    if name == "receipts":
                        row["data"] = base64.b64decode(row["data"], validate=True)
                    _check_restored(name, row)
                    for column, table in links.items():
                        if row.get(column) is not None:
                            row[column] = ids[table][row[column]]
                    if name != "goal_entries":
                        row["user_id"] = uid()
                    ids[name][item["id"]] = run(
                        f"INSERT INTO {name} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", *row.values())
                    count += 1
            auth.update_profile(currency=data.get("currency"))
            db._account()
        except (KeyError, TypeError, AttributeError, InvalidOperation, binascii.Error, ValueError) as error:
            raise ValueError(f"The backup file is damaged ({error}). Nothing was changed.") from None
    return {"restored": count}
