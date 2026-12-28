"""Sending a push to someone's phone through ntfy, in one place (APP-STANDARD 15).

Carried into each app by the design updater (like du_web.py): don't edit it in an app; change it in design-uniformity.
Standard library only. The app keeps what to send, when, how often, the wording and any history, and where the address
and token live.

    from .du_notify import press, send

    sent = send(server, topic, "Backup failed", "The NAS didn't answer.", token=token, app="SafeHarbour",
                priority="high", tags=["warning"], click=f"{public_url}/runs/12",
                buttons=[press("Try again", f"{public_url}/n/abc123")])
    if not sent:                        # it never raises for a push that didn't go, so a job carries on
        show(sent.error)                # a sentence for Settings: "ntfy refused SafeHarbour's token."
        again = sent.temporary          # ntfy was down, busy or broken: worth trying later. False: it won't help

A failed push is logged here too, so an app needn't. The token is never in an error or the log, and a redirect is
refused, because following one would hand the token to wherever it points.
"""
import base64
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

log = logging.getLogger("du_notify")

PRIORITY = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}
TOPIC = re.compile(r"[A-Za-z0-9_-]{1,64}")
LONGEST = 3500          # bytes. Over 4096, ntfy makes the message a file to download; over 8192 for the lot, it refuses it


@dataclass(frozen=True)
class Sent:
    """What happened. True in an `if` when ntfy took it."""
    ok: bool
    error: "str | None" = None
    temporary: bool = False

    def __bool__(self):
        return self.ok


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_open = urllib.request.build_opener(_NoRedirects).open


# ---------- buttons (ntfy shows up to three) ----------
def view(label, url) -> dict:
    """Opens a page on the phone."""
    return {"action": "view", "label": label, "url": url}


def press(label, url) -> dict:
    """POSTs to the app without opening it, then clears the push. Anyone holding the push can use it, so the address
    needs its own single-use token in it."""
    return {"action": "http", "label": label, "url": url, "method": "POST", "clear": True}


# ---------- the address ----------
def split_address(address) -> "tuple[str, str]":
    """"http://host/topic" as (server, topic), for an app that keeps both as one. ValueError says what's wrong."""
    u = urlsplit((address or "").strip())
    server, _, topic = u.path.strip("/").rpartition("/")
    if u.scheme not in ("http", "https") or not u.netloc or server or not TOPIC.fullmatch(topic):
        raise ValueError("The ntfy address needs the topic at the end, like http://192.168.4.142/my-app.")
    return f"{u.scheme}://{u.netloc}", topic


def in_quiet(now: datetime, start: str, end: str) -> bool:
    """Is `now`, in the reader's own time zone, inside quiet hours like "22:00" to "07:00"? The same time twice: never."""
    t = now.strftime("%H:%M")
    return (t >= start or t < end) if start > end else start <= t < end


# ---------- sending ----------
def send(server, topic, title, message, *, token=None, app="the app", priority="default", tags=(), click=None,
         buttons=(), attach=None, at=None, timeout=10) -> Sent:
    """Send one push now and wait for ntfy's answer.

    priority  a name from PRIORITY, or 1 to 5
    attach    a picture's path, for a push with it in
    at        a datetime or Unix time to arrive at, up to 3 days off. ntfy holds it; past or under a minute off: now
    """
    s = _send(server, topic, title, message, token, app, priority, tags, click, buttons, attach, at, timeout)
    if not s:
        log.warning("Push not sent: %s", s.error)
    return s


def send_soon(*args, done=None, **kw) -> threading.Thread:
    """send() from its own thread, for a caller that mustn't wait. done(sent) runs there afterwards: open a new
    database connection in it."""
    def go():
        s = send(*args, **kw)
        if done:
            try:
                done(s)
            except Exception:               # noqa: BLE001  the push itself is finished with
                log.exception("After a push")
    t = threading.Thread(target=go, name="ntfy", daemon=True)
    t.start()
    return t


def _send(server, topic, title, message, token, app, priority, tags, click, buttons, attach, at, timeout) -> Sent:
    server, topic, token = (server or "").strip().rstrip("/"), (topic or "").strip(), (token or "").strip()
    if not server or not topic:
        return Sent(False, "Phone notifications aren't set up.")
    where = urlsplit(server)
    if where.scheme not in ("http", "https") or not where.hostname:
        return Sent(False, "ntfy's address should start with http:// or https://.")
    if not TOPIC.fullmatch(topic):
        return Sent(False, "An ntfy topic is letters, digits, - and _ only.")
    if not re.fullmatch(r"[!-~]*", token):               # said here, as http.client's own error would quote it
        return Sent(False, "The ntfy token has a space or odd character in it.")
    title, message = str(title or "")[:250], _short(str(message or "") or str(title or ""))
    push = {"title": title, "message": message, "priority": _priority(priority)}
    if tags:
        push["tags"] = [tags] if isinstance(tags, str) else list(tags)
    if click:
        push["click"] = click
    if buttons:
        push["actions"] = list(buttons)[:3]
    if at is not None:
        at = at.timestamp() if isinstance(at, datetime) else float(at)
        if at > time.time() + 60:
            push["delay"] = str(int(at))
    headers = {"User-Agent": "du_notify", **({"Authorization": f"Bearer {token}"} if token else {})}
    try:
        if attach is None:
            req = urllib.request.Request(server, json.dumps({"topic": topic, **push}, ensure_ascii=False).encode("utf-8", "replace"),
                                         {**headers, "Content-Type": "application/json"}, method="POST")
        else:                                            # the body is the picture, so the rest goes in headers
            words = {k: json.dumps(v) if k == "actions" else ",".join(v) if k == "tags" else str(v) for k, v in push.items()}
            req = urllib.request.Request(f"{server}/{quote(topic)}", Path(attach).read_bytes(),
                                         {**headers, "Filename": _header(Path(attach).name),
                                          **{k.title(): _header(v) for k, v in words.items()}}, method="PUT")
    except OSError as e:
        return Sent(False, f"Couldn't read the picture to send ({type(e).__name__}).")
    try:
        with _open(req, timeout=timeout) as r:
            r.read()
        return Sent(True)
    except urllib.error.HTTPError as e:
        e.close()
        return _refused(e.code, topic, app)
    except Exception as e:                               # noqa: BLE001  a push must never break a job
        why = getattr(e, "reason", e)
        why = "it took too long" if isinstance(why, TimeoutError) else getattr(why, "strerror", None) or type(why).__name__
        return Sent(False, f"Couldn't reach ntfy at {where.hostname}: {why}.", True)


def _refused(code, topic, app) -> Sent:
    if 300 <= code < 400:
        return Sent(False, "ntfy's address sends you somewhere else. Use the address it ends up at.")
    why = {401: f"ntfy refused {app}'s token.", 403: f"{app}'s token can't write to the topic {topic}.",
           413: "ntfy says the message or picture is too big.", 429: f"ntfy is limiting how much {app} can send."}
    return Sent(False, why.get(code, f"ntfy answered {code}."), code == 429 or code >= 500)


def _priority(p) -> int:
    return PRIORITY.get(p, 3) if isinstance(p, str) and not p.isdigit() else min(5, max(1, int(p or 3)))


def _short(s: str) -> str:
    b = s.encode("utf-8", "replace")
    return s if len(b) <= LONGEST else b[:LONGEST - 3].decode("utf-8", "ignore") + "…"


def _header(s: str) -> str:
    """Headers are ASCII on one line, so anything else goes in RFC 2047's coding, which ntfy reads."""
    if re.fullmatch(r"[ -~]*", s) and "=?" not in s:
        return s
    return f"=?UTF-8?B?{base64.b64encode(s.encode('utf-8', 'replace')).decode()}?="
