"""Checking for a new version, and asking the host to install it.

Granary can't update itself: controlling Docker from inside a container would mean controlling the whole
machine. It leaves an empty request file instead. A service on the host, set up by install.sh, notices it
and runs the normal update. The file's contents are never read, so nothing can be passed along with it.
"""
import os
import re
import time
from pathlib import Path

import httpx

from . import __version__

LATEST = "https://api.github.com/repos/D1LLeX/granary/releases/latest"


class UpdateError(Exception):
    pass


def folder() -> Path:
    return Path(os.environ.get("GRANARY_UPDATE", "/update"))


def number(version: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:3])


def check() -> dict:
    try:
        r = httpx.get(LATEST, timeout=10, headers={"Accept": "application/vnd.github+json"})
        body = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise UpdateError("Couldn't reach GitHub to check. Try again when you're online.") from e
    if r.status_code != 200 or not number(str(body.get("tag_name"))):
        raise UpdateError(f"GitHub couldn't say what the latest version is (error {r.status_code}). Try again later.")
    return {"version": __version__, "latest": body["tag_name"].lstrip("v"), "notes": body.get("body") or "",
            "newer": number(body["tag_name"]) > number(__version__), **status()}


def _age(path: Path) -> float | None:
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return None


def status() -> dict:
    """`state` is ready, running, ok or failed. Without the host service, `can_update` is false."""
    ask, file = folder() / "ask", folder() / "state" / "status"
    try:
        state = file.read_text().strip()
    except OSError:
        return {"can_update": False, "state": "", "version": __version__}
    waiting = _age(ask / "request")
    if waiting is not None:
        state = "running" if waiting < 120 else "failed"  # normally picked up at once
    elif state == "running" and (_age(file) or 0) > 1800:
        state = "failed"  # the machine was probably restarted partway
    return {"can_update": os.access(ask, os.W_OK), "state": state, "version": __version__}


def request():
    now = status()
    if not now["can_update"]:
        raise UpdateError("This copy of Granary can't update itself")
    if now["state"] == "running":
        raise UpdateError("An update is already running")
    try:
        file = folder() / "ask" / "request"
        file.unlink(missing_ok=True)  # one that was never picked up
        file.touch()
    except OSError as e:
        raise UpdateError("Couldn't ask for the update") from e
