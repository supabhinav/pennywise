"""Made-up statements and messages in the layouts that banks and UPI apps commonly use."""

import base64
import io

import pytest
from conftest import PASSWORD

from money_manager import auth, db
from money_manager.statements import import_rows, read_messages, read_statement


def read(raw, **options):
    return read_statement(base64.b64encode(raw if isinstance(raw, bytes) else raw.encode()).decode(), **options)


def pdf(lines, password=None):
    """Each line is a list of (x, text). Text that starts with > ends at x."""
    from reportlab.lib.pdfencrypt import StandardEncryption
    from reportlab.pdfgen import canvas

    from money_manager.files import _pdf_fonts

    out, font = io.BytesIO(), _pdf_fonts()[0]
    page = canvas.Canvas(out, encrypt=StandardEncryption(password, strength=password and 128) if password else None)
    for start in range(0, len(lines), 45):
        page.setFont(font, 8)
        for i, line in enumerate(lines[start:start + 45]):
            for x, text in line:
                (page.drawRightString if text[0] == ">" else page.drawString)(x, 800 - 16 * i, text.lstrip(">"))
        page.showPage()
    page.save()
    return out.getvalue()


def brief(found):
    return [(r["date"], r["type"], r["amount"], r["note"]) for r in found["rows"]]


BANK_HEAD = [(30, "Date"), (90, "Narration"), (300, "Value Dt"), (355, "Withdrawal Amt."), (430, "Deposit Amt."), (510, "Closing Balance")]


def bank(day, note, out, into, balance):
    cells = [(30, day), (90, note), (300, day), (510 + 50, ">" + balance)]
    return cells + ([(410, ">" + out)] if out else []) + ([(480, ">" + into)] if into else [])


def test_csv():
    db.add_transaction("expense", 250, "food", "x", "2026-03-02")
    text = ("Account: XX1234\n\nTxn Date,Narration,Withdrawal Amt,Deposit Amt,Balance\n"
            '02/03/2026,UPI-SWIGGY-ORDER,250.00,,"9,750.00"\n02/03/2026,UPI-SWIGGY-ORDER,250.00,,"9,500.00"\n'
            '03/03/2026,SALARY MARCH,,"50,000.00","59,500.00"\n,Closing,,,1\n')
    found = read(text)
    # One of the two equal payments is saved already, so only one is a duplicate.
    assert [(r["type"], r["amount"], r["category"], r["use"]) for r in found["rows"]] == [
        ("expense", 250, "food", False), ("expense", 250, "food", True), ("income", 50000, "salary", True)]
    assert found["skipped"] == 1 and found["rows"][0]["method"] == "upi"
    with pytest.raises(ValueError, match="Row 2"):
        import_rows([found["rows"][1], {**found["rows"][1], "amount": -1}])
    assert db.list_transactions()["count"] == 1
    assert import_rows(found["rows"][1:])["saved"] == 2
    assert not any(r["use"] for r in read(text)["rows"])
    signed = read("Date;Description;Amount\n2026-03-01;Shop;-12.5\n2026-03-01;Gift;20")["rows"]
    assert [(r["type"], r["amount"]) for r in signed] == [("expense", 12.5), ("income", 20)]


def test_excel():
    from datetime import datetime

    from openpyxl import Workbook

    book, out = Workbook(), io.BytesIO()
    for line in (["My Bank"], ["Txn Date", "Description", "Debit", "Credit", "Balance"],
                 [datetime(2026, 3, 2), "UPI/ZOMATO", 240.5, None, 100], ["03 Mar 2026", "Interest", None, "1,012.00", 1112]):
        book.active.append(line)
    book.save(out)
    assert brief(read(out.getvalue())) == [("2026-03-02", "expense", 240.5, "UPI/ZOMATO"), ("2026-03-03", "income", 1012, "Interest")]


def test_bank_pdf_with_running_balance():
    lines = [[(30, "HDFC BANK Statement of account")], [(30, "From : 01/03/2026 To : 14/03/2026")], BANK_HEAD,
             bank("01/03/26", "UPI-ZOMATO-ZOMATO@HDFC", "240.00", "", "9,760.00"),
             [(90, "ORDER-606012345678")],
             bank("02/03/26", "NEFT CR-ACME LTD-SALARY", "", "50,000.00", "59,760.00"),
             bank("03/03/26", "UPI-UBER INDIA", "185.50", "", "59,574.50"),
             [(200, "Page No. 1")], [(30, "Total 425.50 50,000.00")]]
    found = read(pdf(lines))
    assert brief(found) == [("2026-03-01", "expense", 240, "UPI-ZOMATO-ZOMATO@HDFC ORDER-606012345678"),
                            ("2026-03-02", "income", 50000, "NEFT CR-ACME LTD-SALARY"),
                            ("2026-03-03", "expense", 185.5, "UPI-UBER INDIA")]
    assert [r["category"] for r in found["rows"]] == ["food", "salary", "transport"]
    newest_first = read(pdf(lines[:3] + [lines[6], lines[5], lines[3]]))
    assert [r["type"] for r in newest_first["rows"]] == ["expense", "income", "expense"]


def test_bank_pdf_zero_columns_opening_balance_and_many_pages():
    head = [(30, "Txn Date"), (100, "Description"), (330, "Debit"), (410, "Credit"), (500, "Balance")]
    lines, balance = [head, [(100, "Opening Balance"), (530, ">1,000.00")]], 1000
    for i in range(100):
        into = i % 3 == 0
        balance += 30 if into else -10
        lines.append([(30, f"{1 + i // 10:02d} Mar 2026"), (100, f"Item {i}"), (355, ">0.00" if into else ">10.00"),
                      (440, ">30.00" if into else ">0.00"), (530, f">{balance:,.2f}")])
    rows = read(pdf(lines))["rows"]
    assert [(r["type"], r["amount"], r["note"]) for r in rows] == [
        (("income", 30, f"Item {i}") if i % 3 == 0 else ("expense", 10, f"Item {i}")) for i in range(100)]


def test_upi_app_pdfs():
    phonepe = read(pdf([
        [(30, "Transaction Statement for +91XXXXXXX210")], [(30, "Mar 01, 2026 - Mar 14, 2026")],
        [(30, "Date"), (120, "Transaction Details"), (400, "Type"), (500, "Amount")],
        [(30, "Mar 05, 2026"), (120, "Paid to Zomato Ltd"), (400, "DEBIT"), (500, "₹240")],
        [(30, "09:12 pm"), (120, "Transaction ID T2603052112345678")], [(120, "UTR No. 606412345678")], [(120, "Paid by XXXX1234")],
        [(30, "Mar 04, 2026"), (120, "Received from Ravi Kumar"), (400, "CREDIT"), (500, "₹1,500.50")],
        [(30, "10:01 am"), (120, "Transaction ID T2603041001")], [(30, "This is an automatically generated statement. PhonePe")]]))
    assert brief(phonepe) == [("2026-03-05", "expense", 240, "Zomato Ltd"), ("2026-03-04", "income", 1500.5, "Ravi Kumar")]
    assert {r["method"] for r in phonepe["rows"]} == {"upi"} and phonepe["rows"][0]["category"] == "food"

    gpay = read(pdf([
        [(30, "Google Pay Transaction statement")], [(30, "Date & time"), (150, "Transaction details"), (480, "Amount")],
        [(30, "05 Mar, 2026"), (150, "Paid to Uber India"), (480, "₹185.50")], [(30, "09:12 PM"), (150, "UPI Transaction ID: 606412345678")],
        [(150, "Paid by HDFC Bank 1234")],
        [(30, "06 Mar, 2026"), (150, "Self transfer to SBI 9876"), (480, "₹5,000")], [(30, "09:15 PM"), (150, "UPI Transaction ID: 606412345679")]]))
    assert [(r["type"], r["amount"], r["note"], r["use"]) for r in gpay["rows"]] == [
        ("expense", 185.5, "Uber India", True), ("expense", 5000, "Self transfer to SBI 9876", False)]

    paytm = read(pdf([  # no year on the rows; December belongs to last year
        [(30, "Paytm Statement for 20 DEC'25 - 14 MAR'26")], [(30, "Date & Time"), (120, "Transaction Details"), (330, "Your Account"), (480, "Amount")],
        [(30, "05 Mar"), (120, "Paid to Cafe Mocha"), (330, "HDFC Bank"), (480, "- Rs.120")], [(30, "4:15 PM"), (120, "UPI Ref No: 606412345678")],
        [(30, "21 Dec"), (120, "Received from Mina"), (330, "HDFC Bank"), (480, "+ Rs.300.25")]]))
    assert brief(paytm) == [("2026-03-05", "expense", 120, "Cafe Mocha"), ("2025-12-21", "income", 300.25, "Mina")]


def test_card_pdf_warns_when_the_direction_is_unknown():
    rows = read(pdf([[(30, "Date"), (100, "Transaction Description"), (480, "Amount (in Rs.)")],
                     [(30, "02/03/2026"), (100, "AMAZON MUMBAI"), (520, ">1,299.00")],
                     [(30, "03/03/2026"), (100, "NETBANKING TRANSFER"), (520, ">5,000.00 Cr")]]))["rows"]
    assert [(r["type"], r["amount"], r["note"], r["warning"]) for r in rows] == [
        ("expense", 1299, "AMAZON MUMBAI", "Check: in or out?"), ("income", 5000, "NETBANKING TRANSFER", "")]


def test_locked_and_unreadable_files():
    lines = [BANK_HEAD, bank("01/03/26", "UPI-ZOMATO", "240.00", "", "9,760.00")]
    locked = pdf(lines, "SECRET1")
    with pytest.raises(ValueError, match="needs its password"):
        read(locked)
    with pytest.raises(ValueError, match="Wrong password"):
        read(locked, password="nope")
    assert read(locked, password="SECRET1")["rows"][0]["amount"] == 240
    from pypdf import PdfReader, PdfWriter
    writer, out = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf(lines)))), io.BytesIO()
    writer.encrypt("SECRET2", algorithm="AES-256")
    writer.write(out)
    assert read(out.getvalue(), password="SECRET2")["rows"][0]["amount"] == 240
    for raw, message in ((b"hello", "No header row"), (b"%PDF-1.4 broken", "PDF"), (b"PK broken", "Excel"), (b"\xd0\xcf\x11\xe0x", "Excel"),
                         (pdf([[(30, " ")]]), "scanned"), (pdf([[(30, "Dear customer")]]), "No transactions"), (b"", "empty")):
        with pytest.raises(ValueError, match=message):
            read(raw)
    with pytest.raises(ValueError, match="valid file"):
        read_statement("***")


SMS = [
    ("Sent Rs.240.00\nFrom HDFC Bank A/C *1234\nTo ZOMATO\nOn 05/03/26\nRef 606412345678\nNot You? Call 18002586161", "expense", 240, "ZOMATO", "2026-03-05", "upi?"),
    ("ICICI Bank Acct XX123 debited for Rs 185.50 on 05-Mar-26; UBER INDIA credited. UPI:606412345671. Call 18002662 for dispute.", "expense", 185.5, "UBER INDIA", "2026-03-05", "upi"),
    ("Dear UPI user A/C X1234 debited by 60.0 on date 05Mar26 trf to SHARMA STORES Refno 606412345672. If not u? call 1800111109. -SBI", "expense", 60, "SHARMA STORES", "2026-03-05", "upi"),
    ("INR 99.00 debited\nA/c no. XX1234\n05-03-26, 09:12:33\nUPI/P2M/606412345673/CAFE MOCHA\nNot you? SMS BLOCKUPI", "expense", 99, "CAFE MOCHA", "2026-03-05", "upi"),
    ("Sent Rs.40.00 from Kotak Bank AC X1234 to tea.stall@paytm on 05-03-26.UPI Ref 606412345674. Not you, kotak.com/fraud", "expense", 40, "tea.stall@paytm", "2026-03-05", "upi"),
    ("Rs.900.00 credited to HDFC Bank A/c XX1234 on 06-03-26 from VPA ravi@ybl (UPI 606512345675)", "income", 900, "ravi@ybl", "2026-03-06", "upi"),
    ("Dear SBI User, your A/c X1234-credited by Rs.750 on 06Mar26 transfer from MINA SHAH Ref No 606512345676 -SBI", "income", 750, "MINA SHAH", "2026-03-06", "bank transfer"),
    ("Rs.1,299.00 spent on ICICI Bank Card XX9001 on 06-Mar-26 at AMAZON. Avl Lmt: Rs 48,000.00. To dispute call 18002662", "expense", 1299, "AMAZON", "2026-03-06", "credit card"),
]


@pytest.mark.parametrize("text, type, amount, note, day, method", SMS)
def test_bank_messages(text, type, amount, note, day, method):
    r = read_messages(text)["rows"][0]
    assert (r["type"], r["amount"], r["note"], r["date"], r["warning"]) == (type, amount, note, day, "")
    assert method == "upi?" or r["method"] == method


def test_many_messages_at_once():
    ignored = ["123456 is your OTP for Rs 500 paid at AMAZON. Do not share.", "Ravi has requested Rs 300 on Google Pay. Money will be debited on approval.",
               "Rs 499 will be debited on 20-03-26 for NETFLIX", "UPI payment of Rs 80 sent to X failed.", "Hello, lunch at 1?"]
    every = [s[0] for s in SMS]
    found = read_messages("\n\n".join(every + ignored + every[:1]))  # the first is pasted twice
    assert len(found["rows"]) == 9 and found["skipped"] == 5
    assert [r["use"] for r in found["rows"]] == [True] * 8 + [False]
    assert len(read_messages("\n".join(every))["rows"]) == 8  # no empty lines between messages
    undated = read_messages("Rs 50 paid to TEA STALL via UPI. Avl bal Rs 100")["rows"][0]
    assert (undated["amount"], undated["date"], undated["warning"][:7]) == (50, "2026-03-15", "No date")
    atm = read_messages("Rs.2000 withdrawn at ATM on 05-03-26 from A/c XX1234")["rows"][0]
    assert atm["use"] is False and atm["amount"] == 2000
    for text in ("", "hello", None):
        with pytest.raises(ValueError, match="No payments"):
            read_messages(text)
    assert import_rows(found["rows"][:8])["saved"] == 8
    assert not any(r["use"] for r in read_messages("\n\n".join(every))["rows"])
    with db.as_user(auth.register("ravi", PASSWORD)[0]):  # someone else's records are not duplicates
        assert all(r["use"] for r in read_messages("\n\n".join(every))["rows"])
