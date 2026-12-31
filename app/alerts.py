"""Expiration and rotation alerts by Gmail (OAuth) and ntfy."""
import base64
import hashlib
import logging
import os
import secrets
import threading
import time
from datetime import date, datetime
from email.message import EmailMessage
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from . import db

log = logging.getLogger("granary.alerts")
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
SCOPE = "https://www.googleapis.com/auth/gmail.send"  # can send; can't read mail


class AlertError(Exception):
    pass


# --- Gmail ---------------------------------------------------------------

def redirect_uri() -> str:
    # Google only allows a loopback address here. If the browser is on another device the page
    # won't load, and the user pastes its address into Granary instead.
    return f"http://127.0.0.1:{os.environ.get('GRANARY_PORT', '8420')}/"


def gmail_start(c, client_id: str, client_secret: str) -> str:
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(24)
    values = {"gmail_client_id": client_id, "gmail_verifier": verifier, "gmail_state": state}
    if client_secret:
        values["gmail_client_secret"] = client_secret
    db.put_settings(c, values)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri(), "response_type": "code", "scope": SCOPE,
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def _token(data: dict) -> dict:
    try:
        r = httpx.post(TOKEN_URL, data=data, timeout=15)
        body = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise AlertError("Couldn't reach Google") from e
    if r.status_code != 200:
        if body.get("error") == "invalid_grant":
            raise AlertError("Google sign-in has expired or was refused. Connect Gmail again. If this happens "
                             "weekly, publish your Google app (see the Gmail guide).")
        raise AlertError(f"Google refused: {body.get('error_description') or body.get('error')}")
    return body


def gmail_finish(url: str):
    q = parse_qs(urlparse(url.strip()).query)
    if "error" in q:
        raise AlertError(f"Google sign-in was cancelled ({q['error'][0]})")
    with db.connect() as c:
        s = db.get_settings(c)
    if not q.get("code") or not s.get("gmail_state") or \
            not secrets.compare_digest(q.get("state", [""])[0].encode(), s["gmail_state"].encode()):
        raise AlertError("That address isn't from the latest sign-in. Press Connect and try again.")
    body = _token({"client_id": s["gmail_client_id"], "client_secret": s["gmail_client_secret"],
                   "code": q["code"][0], "code_verifier": s["gmail_verifier"],
                   "grant_type": "authorization_code", "redirect_uri": redirect_uri()})
    if not body.get("refresh_token"):
        raise AlertError("Google didn't return a lasting sign-in. Press Connect and try again.")
    with db.connect() as c:
        db.put_settings(c, {"gmail_refresh_token": body["refresh_token"], "gmail_state": "", "gmail_verifier": "",
                            "gmail_error": ""})


def send_gmail(s: dict, title: str, text: str):
    token = _token({"client_id": s["gmail_client_id"], "client_secret": s["gmail_client_secret"],
                    "refresh_token": s["gmail_refresh_token"], "grant_type": "refresh_token"})["access_token"]
    m = EmailMessage()
    m["To"], m["Subject"] = s["gmail_to"], title
    m.set_content(text)
    try:
        r = httpx.post(SEND_URL, json={"raw": base64.urlsafe_b64encode(m.as_bytes()).decode()},
                       headers={"Authorization": f"Bearer {token}"}, timeout=15)
    except httpx.HTTPError as e:
        raise AlertError("Couldn't reach Gmail") from e
    if r.status_code != 200:
        hint = " Is the Gmail API turned on for your Google project?" if r.status_code == 403 else ""
        raise AlertError(f"Gmail refused the message (error {r.status_code}).{hint}")


# --- ntfy ----------------------------------------------------------------

def send_ntfy(s: dict, title: str, text: str):
    headers = {"Authorization": f"Bearer {s['ntfy_token']}"} if s["ntfy_token"] else {}
    try:
        r = httpx.post(s["ntfy_url"], timeout=15, headers=headers,
                       json={"topic": s["ntfy_topic"], "title": title, "message": text})
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        raise AlertError("Couldn't reach the ntfy server") from e
    if r.status_code != 200:
        raise AlertError(f"ntfy refused the message (error {r.status_code})")


SENDERS = {"gmail": send_gmail, "ntfy": send_ntfy}


def channels(s: dict) -> list[str]:
    out = []
    if s["gmail_refresh_token"] and s["gmail_to"]:
        out.append("gmail")
    if s["ntfy_topic"]:
        out.append("ntfy")
    return out


# --- Digest --------------------------------------------------------------

def pending(c, s: dict, channel: str, today: date) -> list[dict]:
    """Lots that crossed a warning threshold this channel hasn't reported yet."""
    sent = {(r["lot_id"], r["due_on"], r["threshold"])
            for r in c.execute("SELECT * FROM notified WHERE channel=?", (channel,))}
    out = []
    for r in c.execute("""SELECT l.id, l.qty, l.due_on, p.name, p.brand, p.rotate_days, loc.name AS location
                          FROM lots l JOIN products p ON p.id=l.product_id
                          LEFT JOIN locations loc ON loc.id=l.location_id
                          WHERE l.qty>0 AND l.due_on IS NOT NULL ORDER BY l.due_on, p.name"""):
        left = (date.fromisoformat(r["due_on"]) - today).days
        crossed = [t for t in s["alert_days"] if left <= t]
        if crossed and (r["id"], r["due_on"], min(crossed)) not in sent:
            out.append({**dict(r), "left": left, "crossed": crossed})
    return out


def compose(items: list[dict]) -> tuple[str, str]:
    def line(i):
        when = ("today" if i["left"] == 0 else f"in {i['left']} day{'s' * (i['left'] != 1)}" if i["left"] > 0
                else f"{-i['left']} day{'s' * (i['left'] != -1)} ago")
        name = f"{i['brand']} {i['name']}".strip()
        return f"- {i['qty']:g} x {name}: {i['due_on']} ({when})" + (f", {i['location']}" if i["location"] else "")
    use = [i for i in items if not i["rotate_days"]]
    rotate = [i for i in items if i["rotate_days"]]
    parts = []
    if use:
        parts.append("Use before the date:\n" + "\n".join(map(line, use)))
    if rotate:
        parts.append("Rotate:\n" + "\n".join(map(line, rotate)))
    n = len(items)
    return f"Granary: {n} item{'s' * (n != 1)} to use or rotate", "\n\n".join(parts)


def run(today: date | None = None) -> dict:
    """Send anything outstanding. A failed channel stays outstanding and is retried."""
    today = today or date.today()
    results = {}
    with db.connect() as c:
        s = db.get_settings(c)
        todo = {ch: pending(c, s, ch, today) for ch in channels(s)}
    for ch, items in todo.items():
        error = ""
        if items:
            try:
                SENDERS[ch](s, *compose(items))
            except AlertError as e:
                error = str(e)
                log.warning("%s alert failed: %s", ch, error)
        with db.connect() as c:
            if items and not error:
                # The lot may have been deleted while sending; only record those still there.
                c.executemany("""INSERT OR IGNORE INTO notified SELECT ?,id,?,? FROM lots WHERE id=?""",
                              [(ch, i["due_on"], t, i["id"]) for i in items for t in i["crossed"]])
            db.put_settings(c, {f"{ch}_error": error})
        results[ch] = error or f"sent {len(items)}"
    return results


def scheduler(stop: threading.Event):
    """Once a day at the alert time; hourly retries if a channel failed."""
    done_on, retry_at = None, 0.0
    while not stop.wait(20):
        try:
            now = datetime.now()
            with db.connect() as c:
                at = db.get_settings(c)["alert_time"]
            if done_on != now.date() and now.strftime("%H:%M") >= at and time.monotonic() >= retry_at:
                if any(not r.startswith("sent") for r in run().values()):
                    retry_at = time.monotonic() + 3600
                else:
                    done_on = now.date()
        except Exception:
            log.exception("Alert check failed")
            retry_at = time.monotonic() + 3600
