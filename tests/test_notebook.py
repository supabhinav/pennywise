"""The notebook: free-written notes whose lines become transactions or budgets."""

import pytest
from conftest import PASSWORD
from starlette.testclient import TestClient

from money_manager import auth, db, files, notebook, statements
from money_manager.web import create_app

LOG = """# Monday
- Milk 60
Rent - 12,000
Swiggy Rs. 1.2k
Salary +50000
just a reminder, no amount
"""


def test_lines_amounts_types_and_categories():
    note = notebook.get_note(notebook.add_note("Week", "log", LOG)["id"])
    found = [(l["label"], l["type"], l["amount"], l["category"]) for l in note["lines"]]
    assert found == [("Milk", "expense", 60, "groceries"), ("Rent", "expense", 12000, "housing"),
                     ("Swiggy", "expense", 1200, "food"), ("Salary", "income", 50000, "salary")]
    assert (note["expense"], note["income"], note["net"]) == (13260, 50000, 36740)


@pytest.mark.parametrize("line, amount", [
    ("Tea 20", 20), ("Laptop 1,20,000", 120000), ("Car 2.5 lakh", 250000), ("Petrol \u20b9899.50", 899.5),
    ("2 samosas 30", 30), ("Fees 3k", 3000)])
def test_amount_formats(line, amount):
    assert notebook.read_lines(line, "log")["lines"][0]["amount"] == amount


def test_unusable_lines_are_left_out():
    body = "# 500 heading\nno number\nToo much 9999999999\n\n"
    assert notebook.read_lines(body, "log")["lines"] == []


def test_log_becomes_reviewed_rows_and_marks_duplicates():
    note = notebook.add_note("Week", "log", "Milk 60\nTaxi 300")["id"]
    first = notebook.note_rows(note, "2026-03-14")["rows"]
    assert [(r["note"], r["amount"], r["date"], r["use"]) for r in first] == [("Milk", 60, "2026-03-14", True),
                                                                            ("Taxi", 300, "2026-03-14", True)]
    statements.import_rows([{k: r[k] for k in ("date", "type", "amount", "note", "category", "method")} for r in first])
    again = notebook.note_rows(note, "2026-03-14")["rows"]
    assert [r["warning"] for r in again] == ["Possible duplicate"] * 2 and not any(r["use"] for r in again)
    with pytest.raises(ValueError, match="expense log"):
        notebook.note_rows(notebook.add_note("Plan", "plan", "Food 100")["id"])


def test_plan_compares_with_this_month_and_makes_budgets():
    db.add_transaction("expense", 1500, "food", "Dinner", "2026-03-10")
    db.add_transaction("expense", 999, "food", "Old", "2026-02-10")  # last month does not count
    note = notebook.add_note("March", "plan", "Food 6000\nfood extra 1000\nTransport 3k\nMystery 500")["id"]
    plan = notebook.get_note(note)["plan"]
    assert plan["month"] == "2026-03" and plan["unmatched"] == ["Mystery"]
    assert {c["category"]: (c["planned"], c["spent"], c["left"], c["budget"]) for c in plan["categories"]} == {
        "food": (7000, 1500, 5500, None), "transport": (3000, 0, 3000, None)}
    assert notebook.apply_plan(note) == {"budgets": 2, "skipped": ["Mystery"]}
    assert {b["category"]: b["limit"] for b in db.get_budgets()["budgets"]} == {"food": 7000, "transport": 3000}
    assert {c["category"]: c["budget"] for c in notebook.get_note(note)["plan"]["categories"]} == {"food": 7000, "transport": 3000}


def test_checks_on_notes():
    with pytest.raises(ValueError, match="Kind"):
        notebook.add_note("x", "diary")
    with pytest.raises(ValueError, match="characters"):
        notebook.add_note("x", "log", "a" * (notebook.MAX_BODY + 1))
    with pytest.raises(ValueError):
        notebook.add_note("", "log")
    note = notebook.add_note("Old", "log", "Tea 20")["id"]
    notebook.update_note(note, "New", "plan", "Food 100")
    assert notebook.get_note(note)["title"] == "New" and notebook.get_note(note)["kind"] == "plan"
    notebook.delete_note(note)
    with pytest.raises(ValueError, match="no note"):
        notebook.get_note(note)


def test_notes_are_private_and_in_backups(monkeypatch):
    mine = notebook.add_note("Mine", "log", "Tea 20")["id"]
    saved = files.backup()
    assert [n["title"] for n in saved["tables"]["notes"]] == ["Mine"]
    other = auth.register("ravi", PASSWORD)[0]
    with db.as_user(other):
        assert notebook.get_notes()["notes"] == []
        with pytest.raises(ValueError):
            notebook.update_note(mine, "Taken", "log", "")
    notebook.delete_note(mine)
    files.restore(saved, PASSWORD)
    assert [n["title"] for n in notebook.get_notes()["notes"]] == ["Mine"]


def test_notebook_api(monkeypatch):
    monkeypatch.delenv("MONEY_USER")
    web = TestClient(create_app(), base_url="http://127.0.0.1")
    assert web.post("/api/login", json={"username": "asha", "password": PASSWORD}).status_code == 200
    note = web.post("/api/notes", json={"title": "Week", "kind": "log", "body": "Tea 20"}).json()["id"]
    assert web.put(f"/api/notes/{note}", json={"title": "Week", "kind": "log", "body": "Tea 20\nBus 15"}).status_code == 200
    assert web.get(f"/api/notes/{note}").json()["expense"] == 35
    assert len(web.post(f"/api/notes/{note}/rows", json={}).json()["rows"]) == 2
    assert [n["id"] for n in web.get("/api/notes").json()["notes"]] == [note]
    assert web.request("DELETE", f"/api/notes/{note}", json={}).status_code == 200
