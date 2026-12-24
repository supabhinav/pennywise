"""Shared expenses. The only data that more than one user can see.

A user sees a group only after joining it with its code. Everyone in the group can add expenses;
only the person who added an entry, or the group's owner, can delete it.
"""

import secrets

from . import db, rules
from .db import rows, run, rupees, uid


def _member(group_id):
    """The current user's membership. Every function checks this first."""
    found = rows("SELECT m.*, g.owner_id FROM members m JOIN groups g ON g.id = m.group_id "
                 "WHERE m.group_id = ? AND m.user_id = ?", group_id, uid())
    if not found:
        raise ValueError("There is no such group.")
    return found[0]


def create_group(name, members=()) -> dict:
    """`members` are names of friends. They can join later and link their own account."""
    me = rows("SELECT name FROM users WHERE id = ?", uid())[0]["name"]
    if not isinstance(members, (list, tuple)) or len(members) > 30:
        raise ValueError("A group can have at most 30 friends.")
    names = [me, *(rules.clean_name(m) for m in members)]
    if len({n.lower() for n in names}) != len(names):
        raise ValueError("Each person needs a different name.")
    with db.connect():
        group = run("INSERT INTO groups (name, code, owner_id) VALUES (?,?,?)",
                    rules.clean_name(name), secrets.token_hex(5).upper(), uid())
        for i, n in enumerate(names):
            run("INSERT INTO members (group_id, name, user_id) VALUES (?,?,?)", group, n, None if i else uid())
    return {"id": group}


def add_member(group_id, name) -> dict:
    name = rules.clean_name(name)
    with db.connect():
        _member(group_id)
        if rows("SELECT 1 FROM members WHERE group_id = ? AND lower(name) = lower(?)", group_id, name):
            raise ValueError("Each person needs a different name.")
        return {"id": run("INSERT INTO members (group_id, name) VALUES (?,?)", group_id, name)}


def preview_group(code) -> dict:
    """What someone holding the code may see before joining: the names that are still free."""
    found = rows("SELECT id, name FROM groups WHERE code = ?", str(code or "").strip().upper())
    if not found:
        raise ValueError("No group has that code.")
    return {"name": found[0]["name"], "free": [
        {"id": r["id"], "name": r["name"]}
        for r in rows("SELECT id, name FROM members WHERE group_id = ? AND user_id IS NULL", found[0]["id"])]}


def join_group(code, member_id=None) -> dict:
    """Join as one of the free names, or as a new person."""
    with db.connect():
        found = rows("SELECT id FROM groups WHERE code = ?", str(code or "").strip().upper())
        if not found:
            raise ValueError("No group has that code.")
        group = found[0]["id"]
        if rows("SELECT 1 FROM members WHERE group_id = ? AND user_id = ?", group, uid()):
            raise ValueError("You are already in this group.")
        if member_id:
            if not rows("SELECT 1 FROM members WHERE id = ? AND group_id = ? AND user_id IS NULL", member_id, group):
                raise ValueError("That name is already taken.")
            run("UPDATE members SET user_id = ? WHERE id = ?", uid(), member_id)
        else:
            me = rows("SELECT name, username FROM users WHERE id = ?", uid())[0]
            taken = {r["name"].lower() for r in rows("SELECT name FROM members WHERE group_id = ?", group)}
            name = me["name"] if me["name"].lower() not in taken else f"{me['name'][:20]} {secrets.token_hex(2)}"
            run("INSERT INTO members (group_id, name, user_id) VALUES (?,?,?)", group, name, uid())
    return {"id": group}


def add_shared(group_id, payer_id, amount, note, date=None, split=None) -> dict:
    """Split an expense. `split` is a list of member ids for equal shares, or {member id: amount}."""
    paise = rules.to_paise(amount)
    with db.connect():
        _member(group_id)
        everyone = [r["id"] for r in rows("SELECT id FROM members WHERE group_id = ? ORDER BY id", group_id)]
        if isinstance(split, dict):
            if not all(str(k).isdecimal() for k in split):
                raise ValueError("Choose people from this group.")
            shares = {int(k): rules.signed_paise(v) for k, v in split.items()}
            if any(v < 0 for v in shares.values()) or sum(shares.values()) != paise:
                raise ValueError("The shares must add up to the full amount.")
        else:
            chosen = sorted(set(split or everyone))
            each, extra = divmod(paise, len(chosen))  # leftover paise go to the first people
            shares = {m: each + (i < extra) for i, m in enumerate(chosen)}
        if payer_id not in everyone or not set(shares) <= set(everyone):
            raise ValueError("Choose people from this group.")
        return _save(group_id, "expense", payer_id, paise, rules.clean_name(note, "Description", 100), date, shares)


def settle(group_id, from_id, to_id, amount, date=None) -> dict:
    """Record that one member paid another back."""
    paise = rules.to_paise(amount)
    with db.connect():
        _member(group_id)
        if from_id == to_id or len(rows("SELECT id FROM members WHERE group_id = ? AND id IN (?,?)",
                                        group_id, from_id, to_id)) != 2:
            raise ValueError("Choose two different people from this group.")
        return _save(group_id, "settlement", from_id, paise, "Paid back", date, {to_id: paise})


def _save(group_id, kind, payer, paise, note, date, shares) -> dict:
    new_id = run("INSERT INTO shared (group_id, kind, payer_id, paise, note, date, created_by) VALUES (?,?,?,?,?,?,?)",
                 group_id, kind, payer, paise, note, rules.clean_date(date or rules.today().isoformat()), uid())
    for member, share in shares.items():
        run("INSERT INTO shares VALUES (?,?,?)", new_id, member, share)
    return {"id": new_id}


def delete_shared(group_id, id) -> dict:
    with db.connect():
        me = _member(group_id)
        found = rows("SELECT created_by FROM shared WHERE id = ? AND group_id = ?", id, group_id)
        if not found:
            raise ValueError("There is no such entry.")
        if uid() not in (found[0]["created_by"], me["owner_id"]):
            raise ValueError("Only the person who added this, or the group owner, can delete it.")
        run("DELETE FROM shared WHERE id = ?", id)
    return {"id": id}


def delete_group(id) -> dict:
    with db.connect():
        if _member(id)["owner_id"] != uid():
            raise ValueError("Only the group owner can delete the group.")
        run("DELETE FROM groups WHERE id = ?", id)
    return {"id": id}


def leave_group(id) -> dict:
    """The name and its expenses stay, so the balances of the others stay right."""
    with db.connect():
        me = _member(id)
        if me["owner_id"] == uid():
            raise ValueError("You own this group. Delete it instead.")
        run("UPDATE members SET user_id = NULL WHERE id = ?", me["id"])
    return {"id": id}


def _payments(balances: dict[int, int]) -> list[tuple[int, int, int]]:
    """A short list of payments that settles everyone: biggest debt to biggest credit first."""
    left, result = dict(balances), []
    while any(left.values()):
        debtor, creditor = min(left, key=left.get), max(left, key=left.get)
        paise = min(-left[debtor], left[creditor])
        left[debtor] += paise
        left[creditor] -= paise
        result.append((debtor, creditor, paise))
    return result


def get_groups() -> dict:
    result = []
    with db.connect():
        for g in rows("""SELECT g.*, m.id AS me FROM groups g JOIN members m ON m.group_id = g.id
                         WHERE m.user_id = ? ORDER BY g.id""", uid()):
            people = {r["id"]: r for r in rows("SELECT * FROM members WHERE group_id = ? ORDER BY id", g["id"])}
            balances = dict.fromkeys(people, 0)
            entries = rows("SELECT * FROM shared WHERE group_id = ? ORDER BY date DESC, id DESC", g["id"])
            for e in entries:
                balances[e["payer_id"]] += e["paise"]
            for s in rows("SELECT * FROM shares WHERE shared_id IN (SELECT id FROM shared WHERE group_id = ?)", g["id"]):
                balances[s["member_id"]] -= s["paise"]
            result.append({
                "id": g["id"], "name": g["name"], "code": g["code"], "owner": g["owner_id"] == uid(), "me": g["me"],
                "my_balance": rupees(balances[g["me"]]),
                "members": [{"id": p["id"], "name": p["name"], "joined": p["user_id"] is not None,
                             "balance": rupees(balances[p["id"]])} for p in people.values()],
                "settle_up": [{"from_id": a, "to_id": b, "from": people[a]["name"], "to": people[b]["name"],
                               "amount": rupees(p)} for a, b, p in _payments(balances)],
                "entries": [{"id": e["id"], "kind": e["kind"], "payer": people[e["payer_id"]]["name"],
                             "amount": rupees(e["paise"]), "note": e["note"], "date": e["date"],
                             "can_delete": uid() in (e["created_by"], g["owner_id"])} for e in entries[:100]]})
    return {"groups": result}
