"""Put PennyWise on the internet, for free, from this computer.

Tailscale Funnel gives this computer a fixed https address and passes visitors to the app. The data
stays here. The link works only while this program runs: closing it takes PennyWise offline again.
"""

import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

import uvicorn

from . import db


class NotReady(Exception):
    """Something the owner has to do first."""


def _tailscale() -> str:
    found = shutil.which("tailscale") or next(
        (str(p) for p in [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tailscale/tailscale.exe"] if p.exists()), None)
    if not found:
        raise NotReady("Tailscale is not installed. Get it from https://tailscale.com/download, sign in, and start this again.")
    return found


def address(program: str) -> str:
    """This computer's name on the internet, such as my-pc.tail1234.ts.net."""
    try:
        reply = subprocess.run([program, "status", "--json"], capture_output=True, text=True, encoding="utf-8", timeout=20)
        status = json.loads(reply.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise NotReady("Tailscale is not answering. Open the Tailscale app, then start this again.") from None
    name = ((status.get("Self") or {}).get("DNSName") or "").rstrip(".").lower()
    if status.get("BackendState") != "Running" or not name:
        raise NotReady("Tailscale is not connected. Open the Tailscale app and sign in, then start this again.")
    return name


def invite_code() -> str:
    """One code for all sign-ups, kept next to the data. Delete the file to get a new one."""
    file = db.db_path().parent / "invite-code.txt"
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("-".join(secrets.token_hex(2).upper() for _ in range(4)))
    code = file.read_text().strip().upper()
    if len(code) < 12:
        raise NotReady(f"The invite code is too short. Delete {file} to get a new one.")
    return code


def run(create_app, port: int) -> None:
    try:
        program = _tailscale()
        host, invite = address(program), invite_code()
    except NotReady as problem:
        raise SystemExit(str(problem)) from None
    print(f"PennyWise will be online at https://{host}\n"
          f"Invite code for new accounts: {invite}\n"
          f"Data stays here: {db.db_path()}\n"
          "If Tailscale shows a link below, open it once to allow Funnel.\n"
          "Keep this window open. Closing it takes PennyWise offline.\n", flush=True)
    app = create_app(public=host, invite=invite)
    tunnel = subprocess.Popen([program, "funnel", str(port)])  # in the foreground, so it ends with this program
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", server_header=False)
    finally:
        tunnel.terminate()
