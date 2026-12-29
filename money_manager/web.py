"""The web app:  python -m money_manager.web

By default only this computer can open it. MONEY_LAN=1 also lets devices on the same Wi-Fi in,
and MONEY_ONLINE=1 gives it an https address on the internet through Tailscale (see online.py).
"""

import asyncio
import inspect
import json
import os
import re
import socket
import sqlite3
import threading
import uuid
import webbrowser
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import auth, db, files, groups, insights, notebook, online, planning, rules, statements
from .agent import AgentError, MoneyAgent, ai_mode, load_env, money_tools
from .assistant import FreeAssistant
from .guardrails import Blocked

STATIC = Path(__file__).parent / "static"
COOKIE = "pennywise"
CONFIRM_TIMEOUT = 120  # seconds; no answer counts as "no"
MAX_BODY = 8 * 1024 * 1024
MAX_BACKUP = 200 * 1024 * 1024
# WebAssembly is for the receipt reader, which runs inside the browser.
CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self' data:; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


# ---------- requests ----------

async def body(request, limit=MAX_BODY) -> dict:
    # Requiring JSON makes browsers block hidden form posts from other websites.
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Send JSON.")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise HTTPException(413, "That is too large.")
    try:
        result = json.loads(data)
    except ValueError:
        raise HTTPException(400, "Invalid JSON.") from None
    if not isinstance(result, dict):
        raise HTTPException(400, "Send a JSON object.")
    return result


def signed_in(request, allow_locked=False):
    session = auth.find_session(request.cookies.get(COOKIE))
    if session is None:
        raise HTTPException(401, "Please log in.")
    if session["locked"] and not allow_locked:
        raise HTTPException(423, "Enter your PIN.")
    return session


def api(func, limit=MAX_BODY):
    """Make a web endpoint from a plain function. It always runs as the logged-in user.

    Arguments come from the path, plus the query (GET) or the JSON body (everything else).
    """
    names = set(inspect.signature(func).parameters)

    async def endpoint(request):
        user = (await run_in_threadpool(signed_in, request))["id"]
        args = dict(request.query_params) if request.method == "GET" else await body(request, limit)
        args |= request.path_params
        if unknown := set(args) - names:
            raise HTTPException(400, f"Unknown field: {', '.join(sorted(unknown))}.")

        def call():
            with db.as_user(user):
                try:
                    inspect.signature(func).bind(**args)
                except TypeError as error:
                    raise ValueError(f"Something is missing: {error}.") from None
                try:
                    return func(**args)
                except (TypeError, AttributeError, OverflowError, sqlite3.ProgrammingError, sqlite3.InterfaceError) as error:
                    print(f"Bad value for {func.__name__}: {error!r}")
                    raise ValueError("One of the values has the wrong type.") from None

        result = await run_in_threadpool(call)
        return result if isinstance(result, Response) else JSONResponse(result)

    return endpoint


# ---------- logging in ----------

def _cookie(request, response, token):
    response.set_cookie(COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https" or request.url.hostname == request.app.state.public)
    return response


async def register(request):
    data = await body(request)
    client = request.client.host if request.client else ""

    def work():
        if request.app.state.invite:
            auth.check_invite(data.get("invite"), request.app.state.invite, client)
        user, code = auth.register(data.get("username"), data.get("password"), data.get("name"))
        return auth.start_session(user), code

    token, code = await run_in_threadpool(work)
    return _cookie(request, JSONResponse({"recovery_code": code}), token)


async def login(request):
    data = await body(request)
    client = request.client.host if request.client else ""
    token = await run_in_threadpool(
        lambda: auth.start_session(auth.login(data.get("username"), data.get("password"), client)))
    return _cookie(request, JSONResponse({"ok": True}), token)


async def recover(request):
    data = await body(request)
    client = request.client.host if request.client else ""
    code = await run_in_threadpool(auth.recover, data.get("username"), data.get("code"), data.get("password"), client)
    return JSONResponse({"recovery_code": code})


async def logout(request):
    await body(request)
    session = await run_in_threadpool(auth.find_session, request.cookies.get(COOKIE))
    await run_in_threadpool(auth.end_session, request.cookies.get(COOKIE))
    if session:
        request.app.state.chats.pop(session["id"], None)
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE)
    return response


async def session_state(request):
    """What the page needs first: who is logged in, if anyone."""
    session = await run_in_threadpool(auth.find_session, request.cookies.get(COOKIE))
    if session is None or session["locked"]:
        return JSONResponse({"user": None, "locked": session is not None, "name": session and session["name"],
                             "invite": bool(request.app.state.invite)})

    def work():
        with db.as_user(session["id"]):
            planning.run_due()
            return {"user": {**auth.profile(), "id": session["id"]}, "locked": False, "today": rules.today().isoformat(),
                    "assistant": request.app.state.ai,
                    "methods": rules.METHODS, "account_kinds": rules.ACCOUNT_KINDS, "currencies": rules.CURRENCIES}

    return JSONResponse(await run_in_threadpool(work))


async def lock(request):
    await body(request)
    signed_in(request)
    auth.lock(request.cookies[COOKIE])
    return JSONResponse({"ok": True})


async def unlock(request):
    data = await body(request)
    await run_in_threadpool(signed_in, request, True)
    await run_in_threadpool(auth.unlock, request.cookies[COOKIE], data.get("pin"))
    return JSONResponse({"ok": True})


async def change_password(request):
    data, session = await body(request), await run_in_threadpool(signed_in, request)

    def work():
        with db.as_user(session["id"]):
            return auth.change_password(data.get("old"), data.get("new"), request.cookies[COOKIE])

    return JSONResponse(await run_in_threadpool(work))


# ---------- pages that combine several things ----------

def overview() -> dict:
    with db.connect():
        planning.run_due()
        start, end = db.month_range()
        return {"summary": db.get_summary(start, end), "accounts": db.get_accounts(), "budgets": db.get_budgets()["budgets"],
                "recent": db.list_transactions(limit=6)["transactions"], "months": insights.monthly(6)["months"],
                "alerts": planning.get_alerts(), "goals": planning.get_goals()["goals"]}


def alerts() -> dict:
    planning.run_due()
    return {"alerts": planning.get_alerts()}


def delete_one(id) -> dict:
    return {"deleted": db.delete_transactions([id])}


def receipt(id):
    mime, data = files.get_receipt(id)
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


_EXPORTS = {"csv": (files.export_csv, "text/csv"), "pdf": (files.export_pdf, "application/pdf"),
            "xlsx": (files.export_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}


def export(kind, start=None, end=None):
    if kind not in _EXPORTS:
        raise ValueError("Choose csv, xlsx or pdf.")
    make, mime = _EXPORTS[kind]
    return Response(make(start, end), media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="pennywise-{rules.today()}.{kind}"'})


def backup():
    return Response(json.dumps(files.backup()), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="pennywise-backup-{rules.today()}.json"'})


# ---------- assistant ----------

class Chat:
    """One user's conversation, one message at a time."""

    def __init__(self, user, mode, client=None):
        self.user, self.mode = user, mode
        self.agent = MoneyAgent(None, self.confirm, client, self.on_tool) if mode != "free" else FreeAssistant(self.confirm, self.on_tool)
        self.lock = asyncio.Lock()
        self.events = None
        self.pending = {}  # confirmation id -> future

    async def on_tool(self, name, args, ok):
        await self.events.put({"type": "tool", "name": name, "ok": ok})

    async def confirm(self, reason, details):
        key, future = uuid.uuid4().hex, asyncio.get_running_loop().create_future()
        self.pending[key] = future
        await self.events.put({"type": "confirm", "id": key, "reason": reason, "details": details})
        try:
            return await asyncio.wait_for(future, CONFIRM_TIMEOUT)
        except TimeoutError:
            return False
        finally:
            del self.pending[key]

    async def stream(self, text):
        """Yield one JSON line per event, ending with an answer or an error."""
        async with self.lock:
            self.events = asyncio.Queue()
            task = asyncio.create_task(self.answer(text))
            try:
                while True:
                    event = await self.events.get()
                    yield json.dumps(event) + "\n"
                    if event["type"] in ("answer", "error"):
                        return
            finally:
                task.cancel()  # the browser went away

    async def answer(self, text):
        try:
            with db.as_user(self.user):
                event = await self.ask(text)
        except Exception as error:
            event = {"type": "error", "text": "Something unexpected went wrong. Details are in the terminal."}
            print(f"Chat error: {error!r}")
        await self.events.put(event)

    async def ask(self, text) -> dict:
        async def reply():
            try:
                return {"type": "answer", "text": (await self.agent.ask(text)).text}
            except (Blocked, AgentError) as error:
                return {"type": "error", "text": str(error)}

        if self.mode == "free":
            return await reply()
        async with money_tools() as self.agent.session:  # this user's own MCP server
            return await reply()


def _chat(request, user) -> Chat:
    state = request.app.state
    if user not in state.chats:
        state.chats[user] = Chat(user, state.ai, state.client)
    return state.chats[user]


async def chat(request):
    session = await run_in_threadpool(signed_in, request)
    text = (await body(request)).get("message")
    if not isinstance(text, str):
        raise HTTPException(400, "Send a message.")
    return StreamingResponse(_chat(request, session["id"]).stream(text), media_type="application/x-ndjson")


async def confirm(request):
    session = await run_in_threadpool(signed_in, request)
    data = await body(request)
    future = _chat(request, session["id"]).pending.get(data.get("id"))
    if future is None or future.done():
        raise HTTPException(404, "That question has expired.")
    future.set_result(data.get("yes") is True)
    return JSONResponse({"ok": True})


async def reset(request):
    session = await run_in_threadpool(signed_in, request)
    await body(request)
    talk = _chat(request, session["id"])
    async with talk.lock:
        talk.agent.reset()
    return JSONResponse({"ok": True})


# ---------- the app ----------

async def show_error(request, error):
    if isinstance(error, HTTPException):
        return JSONResponse({"error": error.detail}, error.status_code)
    status = 429 if isinstance(error, auth.TooMany) else 401 if isinstance(error, PermissionError) else 400
    return JSONResponse({"error": str(error)}, status)


async def index(request):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


class SafeHeaders:
    """Adds browser protections to every response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = CSP
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                if scope["path"].startswith("/api/"):
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, receive, with_headers if scope["type"] == "http" else send)


def crud(path, get=None, add=None, update=None, delete=None):
    """The usual routes of one kind of record."""
    result = [Route(path, api(get))] if get else []
    result += [Route(path, api(add), methods=["POST"])] if add else []
    result += [Route(path + "/{id:int}", api(update), methods=["PUT"])] if update else []
    return result + ([Route(path + "/{id:int}", api(delete), methods=["DELETE"])] if delete else [])


def post(path, func, **options):
    return Route(path, api(func, **options), methods=["POST"])


def routes() -> list:
    return [
        Route("/", index),
        Route("/api/session", session_state),
        *(Route(f"/api/{f.__name__}", f, methods=["POST"]) for f in (register, login, recover, logout, lock, unlock)),
        post("/api/profile", auth.update_profile), post("/api/pin", auth.set_pin),
        Route("/api/password", change_password, methods=["POST"]), post("/api/delete-user", auth.delete_user),
        Route("/api/overview", api(overview)), Route("/api/alerts", api(alerts)),
        *crud("/api/transactions", db.list_transactions, db.add_transaction, db.update_transaction, delete_one),
        *crud("/api/accounts", db.get_accounts, db.add_account, db.update_account, db.delete_account),
        *crud("/api/transfers", db.list_transfers, db.add_transfer, None, db.delete_transfer),
        *crud("/api/categories", db.get_categories, db.add_category, db.update_category, db.delete_category),
        *crud("/api/budgets", db.get_budgets, db.set_budget), Route("/api/budget-history", api(insights.budget_history)),
        *crud("/api/bills", planning.get_bills, planning.add_recurring, planning.update_recurring, planning.delete_recurring),
        post("/api/bills/{id:int}/pay", planning.pay_bill), post("/api/bills/{id:int}/active", planning.set_recurring_active),
        *crud("/api/goals", planning.get_goals, planning.add_goal, planning.update_goal, planning.delete_goal),
        post("/api/goals/{id:int}/add", planning.add_to_goal),
        *crud("/api/notes", notebook.get_notes, notebook.add_note, notebook.update_note, notebook.delete_note),
        Route("/api/notes/{id:int}", api(notebook.get_note)),
        post("/api/notes/{id:int}/rows", notebook.note_rows), post("/api/notes/{id:int}/budgets", notebook.apply_plan),
        *crud("/api/groups", groups.get_groups, groups.create_group, None, groups.delete_group),
        post("/api/groups/preview", groups.preview_group), post("/api/groups/join", groups.join_group),
        post("/api/groups/{id:int}/leave", groups.leave_group),
        post("/api/groups/{group_id:int}/members", groups.add_member),
        post("/api/groups/{group_id:int}/entries", groups.add_shared), post("/api/groups/{group_id:int}/settle", groups.settle),
        Route("/api/groups/{group_id:int}/entries/{id:int}", api(groups.delete_shared), methods=["DELETE"]),
        Route("/api/report", api(insights.report)), Route("/api/monthly", api(insights.monthly)),
        Route("/api/insights", api(insights.insights)), Route("/api/suggest", api(insights.suggest_category)),
        *crud("/api/receipts", None, files.save_receipt), Route("/api/receipts/{id:int}", api(receipt)),
        post("/api/receipts/read", files.read_receipt),
        post("/api/statement/read", statements.read_statement), post("/api/statement/messages", statements.read_messages),
        post("/api/statement/import", statements.import_rows),
        Route("/api/export/{kind}", api(export)), Route("/api/backup", api(backup)),
        post("/api/restore", files.restore, limit=MAX_BACKUP),
        Route("/api/chat", chat, methods=["POST"]), Route("/api/chat/confirm", confirm, methods=["POST"]),
        Route("/api/chat/reset", reset, methods=["POST"]),
        Mount("/", StaticFiles(directory=STATIC)),
    ]


def create_app(client=None, hosts=(), public=None, invite=None) -> Starlette:
    """MONEY_AI=local uses a free AI model on this computer. The paid Claude one needs MONEY_AI=claude."""
    errors = (HTTPException, ValueError, PermissionError, auth.TooMany)
    app = Starlette(
        routes=routes(), exception_handlers=dict.fromkeys(errors, show_error),
        middleware=[Middleware(SafeHeaders),
                    Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", *hosts, *([public] if public else [])])])
    app.state.public, app.state.invite = public, invite
    app.state.client, app.state.chats = client, {}
    app.state.ai = "claude" if client is not None else ai_mode()
    return app


def lan_address() -> str | None:
    """This computer's address on the local network. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))
            address = probe.getsockname()[0]
        except OSError:
            return None
    private = re.match(r"10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.", address)
    return address if private else None


def cloud(port: int) -> None:
    """Run on a hosting service (Render, Railway, a VPS) behind its https proxy.

    MONEY_PUBLIC_HOST is the site's address, such as pennywise.onrender.com. MONEY_INVITE, if set,
    is the code people need to create an account; without it anyone who finds the site can sign up.
    """
    public = (os.environ.get("MONEY_PUBLIC_HOST") or os.environ.get("RENDER_EXTERNAL_HOSTNAME") or "").strip().lower()
    if not public:
        raise SystemExit("Set MONEY_PUBLIC_HOST to the site's address, such as pennywise.onrender.com.")
    invite = (os.environ.get("MONEY_INVITE") or "").strip().upper() or None
    print(f"PennyWise is running for https://{public}\nData: {db.db_path()}", flush=True)
    uvicorn.run(create_app(public=public, invite=invite), host="0.0.0.0", port=port, log_level="warning",
                server_header=False, proxy_headers=True, forwarded_allow_ips="*")


def main() -> None:
    load_env()
    os.environ.pop("MONEY_USER", None)  # here, only a login decides who the user is
    port = int(os.environ.get("MONEY_PORT") or os.environ.get("PORT") or 8765)
    if os.environ.get("MONEY_CLOUD") == "1":
        return cloud(port)
    if os.environ.get("MONEY_ONLINE") == "1":
        return online.run(create_app, port)
    lan = lan_address() if os.environ.get("MONEY_LAN") == "1" else None
    url = f"http://127.0.0.1:{port}"
    print(f"PennyWise is running at {url}")
    if lan:
        print(f"Other devices on your Wi-Fi: http://{lan}:{port}\nUse this only on a network you trust: the connection is not encrypted.")
    elif os.environ.get("MONEY_LAN") == "1":
        print("No private Wi-Fi address was found, so only this computer can open it.")
    print(f"Data: {db.db_path()}\nPress Ctrl+C to stop.")
    if "MONEY_NO_BROWSER" not in os.environ:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    uvicorn.run(create_app(hosts=[lan] if lan else []), host="0.0.0.0" if lan else "127.0.0.1", port=port,
                log_level="warning", server_header=False)


if __name__ == "__main__":
    main()
