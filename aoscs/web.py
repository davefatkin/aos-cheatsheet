"""A small web page for a club: paste a list, get the sheet. Run with `python -m aoscs serve`.

It has no login of its own. Put it behind Cloudflare Access (and set ACCESS_TEAM_DOMAIN and ACCESS_AUD so
every request's Access token is checked here too), or run it only where you trust everyone who can reach it.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import signal
import shutil
import tempfile
import threading
import sys
import time
import traceback
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from aoscs import __version__, build
from aoscs.access import AccessVerifier
from aoscs.build import LEAVE_OFF_KINDS, ROOT, BuildOptions, _cache, _config, _local
from aoscs.datawatch import DataWatch
from aoscs.notify import Notifier

PAGE_PATH = ROOT / "templates" / "web.html"
CORE_BOX = '<label><input type="checkbox" id="core"{checked}> Universal commands</label>'

MAX_BODY = 200_000
MAX_DRAIN = 1_000_000              # an oversized body up to this is read and dropped; beyond it, just hang up
MAX_LIST_CHARS, MAX_LIST_LINES, MAX_LINE_CHARS = 20_000, 500, 300
MAX_NOTES = 2_000
MAX_ITEMS, MAX_ITEM_CHARS = 50, 200
RATE_BUILDS, RATE_WINDOW_S = 20, 600
MAX_IN_FLIGHT = 4                  # one building, three waiting
SOCKET_TIMEOUT_S = 30
# The page puts everything from the server in with textContent; this policy is the second line.
PAGE_CSP = ("default-src 'none'; script-src {script}; style-src 'unsafe-inline'; connect-src 'self'; "
            "frame-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
MAX_UNMATCHED = 30                 # more than this and it isn't a list with a few typos
ALERT_NAMES = 10                   # names listed in one unmatched alert; the rest are counted
LOCK_WAIT_S = 60                   # past this the edge gives up anyway
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{16}$")

NOT_A_LIST = "That didn't look like a list export."
EMPTY = "Paste your list export first."
TOO_MANY_UNMATCHED = ("A lot of names in this list didn't match the rules data. Check that it's an Age of Sigmar "
                      "list export from the Age of Sigmar app, Sigdex, New Recruit, or War Nexus.")
# Override notes that are normal with one shared overrides file: most lists don't use most overrides.
QUIET_OVERRIDE_NOTES = ("not in this list", "hand-typed, not checked")
STALE_DATA = "The rules data couldn't be updated just now, so this sheet may be a little out of date."
TOO_MUCH = "That's too much text. Paste just the list export."
NO_FACTION = ("Couldn't tell which faction this list is. Paste the whole export, "
              "starting from the list name line at the top.")
OUR_SIDE = "Something's wrong on the sheet maker's side. Dave has been told. Try again later."
TOO_MANY = "You've made a lot of sheets in the last few minutes. Try again shortly."
BUSY = "The sheet maker is busy. Try again in a minute."
EXPIRED_PAGE = ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Sheet expired</title></head>'
                '<body><p>This sheet has expired. <a href="../../">Go back and make it again.</a></p></body></html>')
DENIED_PAGE = ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Sign in</title></head>'
               '<body><p>Sign in through the club login to use the sheet maker.</p></body></html>')
OFFER_LABELS = {"warscrolls": "warscrolls", "tactics": "battle tactic cards", "core": "universal commands"}
SIZE_TITLES = {"Warscrolls (--no-warscrolls)": "warscrolls", "Battle Tactics (--no-tactics)": "tactics"}


class Reject(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _clean(s: str) -> str:
    """Line breaks become \\n; NUL and other control characters (except tab and newline) are dropped."""
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]", "", s)


def _short(s: str, limit: int = MAX_ITEM_CHARS) -> str:
    if len(s) > limit:
        raise Reject(200, TOO_MUCH)
    return _clean(s)


def validate(payload) -> dict:
    """The build request, checked and cleaned, or Reject."""
    if not isinstance(payload, dict):
        raise Reject(400, NOT_A_LIST)
    text, notes = payload.get("list", ""), payload.get("notes", "")
    picks, leave_off = payload.get("picks", {}), payload.get("leave_off", [])
    toggles = {k: payload.get(k, True) for k in ("core", "tactics", "warscrolls")}
    if (not isinstance(text, str) or not isinstance(notes, str) or not isinstance(picks, dict)
            or not isinstance(leave_off, list) or not all(isinstance(v, bool) for v in toggles.values())
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in picks.items())
            or not all(isinstance(x, dict) and isinstance(x.get("kind"), str) and isinstance(x.get("name"), str)
                       for x in leave_off)):
        raise Reject(400, NOT_A_LIST)
    if len(text) > MAX_LIST_CHARS or len(notes) > MAX_NOTES or len(picks) > MAX_ITEMS or len(leave_off) > MAX_ITEMS:
        raise Reject(200, TOO_MUCH)
    text = _clean(text)
    if not text.strip():
        raise Reject(200, EMPTY)
    lines = text.split("\n")
    if len(lines) > MAX_LIST_LINES or any(len(line) > MAX_LINE_CHARS for line in lines):
        raise Reject(200, TOO_MUCH)
    return {"list": text, "notes": _clean(notes), **toggles,
            "picks": {_short(k): _short(v) for k, v in picks.items()},
            "leave_off": [(_short(x["kind"]), _short(x["name"])) for x in leave_off]}


def core_available() -> bool:
    return (_local() / "core-rules.md").exists()


class App:
    def __init__(self, *, build_fn=build.run, notifier: Notifier | None = None, verifier: AccessVerifier | None = None,
                 workdir: Path | None = None, keep_s: float = 3600, sheets_alerts: bool = False, clock=time.time,
                 lock_timeout_s: float = LOCK_WAIT_S):
        self.build_fn, self.verifier = build_fn, verifier
        self.notifier = notifier or Notifier(None)
        self.workdir = Path(workdir or tempfile.mkdtemp(prefix="aoscs-web-"))
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.keep_s, self.sheets_alerts, self.clock = keep_s, sheets_alerts, clock
        self.lock_timeout_s = lock_timeout_s
        self.sheets: dict[str, tuple[Path, float]] = {}
        self.in_flight = 0
        self._recent: dict[str, deque] = {}
        self._state = threading.Lock()
        self._build_lock = threading.Lock()

    # --- bookkeeping ---------------------------------------------------------

    def sweep(self) -> None:
        now = self.clock()
        with self._state:
            old = [t for t, (_, made) in self.sheets.items() if now - made > self.keep_s]
            for t in old:
                self.sheets.pop(t, None)
        for t in old:
            shutil.rmtree(self.workdir / t, ignore_errors=True)

    def sheet(self, token: str, name: str) -> Path | None:
        if not _TOKEN.match(token):
            return None
        with self._state:
            entry = self.sheets.get(token)
        if not entry or self.clock() - entry[1] > self.keep_s or entry[0].name != name or not entry[0].is_file():
            return None
        return entry[0]

    def _allow(self, who: str) -> bool:
        now = self.clock()
        with self._state:
            for k in [k for k, q in self._recent.items() if not q or now - q[-1] > RATE_WINDOW_S]:
                del self._recent[k]
            q = self._recent.setdefault(who, deque())
            while q and now - q[0] > RATE_WINDOW_S:
                q.popleft()
            if len(q) >= RATE_BUILDS:
                return False
            q.append(now)
            return True

    # --- the build -----------------------------------------------------------

    def handle_build(self, payload, who: str | None, client: str = "") -> tuple[int, dict]:
        try:
            req = validate(payload)
        except Reject as e:
            return e.code, {"status": "problem", "fixable": True, "message": e.message}
        if not self._allow(who or client):
            return 429, {"status": "problem", "fixable": True, "message": TOO_MANY}
        with self._state:
            if self.in_flight >= MAX_IN_FLIGHT:
                return 503, {"status": "problem", "fixable": True, "message": BUSY}
            self.in_flight += 1
        try:
            if not self._build_lock.acquire(timeout=self.lock_timeout_s):
                return 503, {"status": "problem", "fixable": True, "message": BUSY}
            try:
                return 200, self._build(req, who)
            finally:
                _reap_orphans()   # while the lock is held no build is waiting on a child of its own
                self._build_lock.release()
        finally:
            with self._state:
                self.in_flight -= 1

    def _build(self, req: dict, who: str | None) -> dict:
        token = secrets.token_urlsafe(12)
        use_core = req["core"] and core_available()
        opts = BuildOptions(out_dir=self.workdir / token, core=use_core, tactics=req["tactics"],
                            warscrolls=req["warscrolls"], notes=req["notes"].strip() or None,
                            picks=req["picks"], leave_off=req["leave_off"])
        try:
            r = self.build_fn(req["list"], opts)
        except Exception as e:
            self.notifier.note("build crashed: " + traceback.format_exc())
            self.notifier.alert("Sheet maker problem", f"build crashed: {type(e).__name__} (details in the log)")
            shutil.rmtree(self.workdir / token, ignore_errors=True)
            return {"status": "problem", "fixable": False, "message": OUR_SIDE}
        if r.fell_back:
            when = _cache_date(r.ref) or "unknown"
            self.notifier.alert("aos-data download failed", f"{r.fell_back} (cached copy from {when})",
                                key=f"fallback:{r.ref}")
        if r.status == "no_faction":
            return {"status": "problem", "fixable": True, "message": NO_FACTION}
        if r.status in ("overrides", "no_data"):
            first = r.errors[0] if r.errors else ""
            self.notifier.alert("Sheet maker problem", f"{r.status}: {first}")
            return {"status": "problem", "fixable": False, "message": OUR_SIDE}
        if r.status == "unmatched":
            items, lines = [], []
            for u in r.unmatched:
                ambiguous = any(c.startswith("ambiguous:") for c in u.candidates)
                candidates = [] if ambiguous else list(u.candidates)
                items.append({"kind": u.kind, "name": u.name, "candidates": candidates,
                              "can_leave_off": u.kind in LEAVE_OFF_KINDS, "ambiguous": ambiguous})
                close = "two texts in the data" if ambiguous else f"close: {', '.join(candidates) or 'none'}"
                lines.append(f"{u.kind}: {u.name} ({close})")
            self._alert_unmatched(r.faction, lines)
            if len(items) > MAX_UNMATCHED:
                return {"status": "problem", "fixable": True, "message": TOO_MANY_UNMATCHED}
            return {"status": "unmatched", "items": items}
        f = r.fitted
        with self._state:
            self.sheets[token] = (Path(f.pdf), self.clock())
        offer = []
        if f.overflow:
            on = {"warscrolls": opts.warscrolls, "tactics": opts.tactics, "core": opts.core}
            for title, _n in r.largest:
                opt = SIZE_TITLES.get(title)
                if opt and on[opt]:
                    offer.append({"option": opt, "label": OFFER_LABELS[opt]})
            if on["core"]:
                offer.append({"option": "core", "label": OFFER_LABELS["core"]})
        if self.sheets_alerts:
            self.notifier.alert("Sheet made", f"{r.name}, {r.faction}, {f.pages} pages"
                                + (f" by {who}" if who else ""), dedupe=False, limited=True)
        for note in r.override_notes:   # housekeeping for whoever keeps the rules, never for club members
            if not any(quiet in note for quiet in QUIET_OVERRIDE_NOTES):
                self.notifier.alert("Override needs attention", note, key="override:" + note)
        hidden = set(r.override_notes)
        notices = [n for n in r.notices if n != r.fell_back] + ([STALE_DATA] if r.fell_back else [])
        warnings = notices + [w for w in r.warnings if "core-rules.md" not in w and w not in hidden]
        return {"status": "ok", "url": f"pdf/{token}/{Path(f.pdf).name}", "name": r.name, "faction": r.faction,
                "pages": f.pages, "columns": f.columns, "font": f.font_pt, "overflow": f.overflow,
                "warnings": warnings, "offer": offer}

    def _alert_unmatched(self, faction: str, lines: list[str]) -> None:
        """One alert per build, however many names; the same set within the hour is sent once."""
        shown = lines[:ALERT_NAMES]
        more = len(lines) - len(shown)
        message = f"{len(lines)} unmatched in {faction}: " + "; ".join(shown) + (f"; and {more} more" if more else "")
        key = "unmatched:" + hashlib.sha256("\n".join(sorted(lines)).encode("utf-8", "replace")).hexdigest()
        self.notifier.alert("Unmatched names", message, key=key, limited=True)

    # --- the page ------------------------------------------------------------

    def page(self) -> tuple[str, str]:
        """The page and its Content-Security-Policy, which allows only this page's own script, by hash."""
        checked = " checked" if _config().get("core", True) else ""
        box = CORE_BOX.format(checked=checked) if core_available() else ""
        html = PAGE_PATH.read_text().replace("{{CORE_BOX}}", box).replace("{{VERSION}}", __version__)
        scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
        hashes = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(js.encode()).digest()).decode() + "'"
                          for js in scripts) or "'none'"
        return html, PAGE_CSP.format(script=hashes)


class Handler(BaseHTTPRequestHandler):
    server_version = "aoscs"
    sys_version = ""
    timeout = SOCKET_TIMEOUT_S          # a client that stops sending can't hold a thread
    protocol_version = "HTTP/1.0"

    @property
    def app(self) -> App:
        return self.server.app

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, data: dict) -> None:
        self._send(code, json.dumps(data).encode(), "application/json")

    def _who(self) -> str | None:
        """The signed-in email, or None without a verifier; raises to deny."""
        if self.app.verifier is None:
            return None
        return self.app.verifier.verify(self.headers.get("Cf-Access-Jwt-Assertion"))["email"]

    def _guard(self):
        try:
            return True, self._who()
        except Exception as e:   # any failure to verify denies
            self.app.notifier.note(f"access denied: {type(e).__name__}: {str(e)[:200]} "
                                   f"(Cf-Connecting-IP, unverified: {str(self.headers.get('Cf-Connecting-IP'))[:64]})")
            self._send(403, DENIED_PAGE.encode(), "text/html; charset=utf-8")
            return False, None

    def do_GET(self):
        try:
            path, _, query = self.path.partition("?")
            if path == "/healthz":
                return self._send(200, b"ok", "text/plain; charset=utf-8")
            ok, _who = self._guard()
            if not ok:
                return
            self.app.sweep()
            if path == "/":
                html, csp = self.app.page()
                return self._send(200, html.encode(), "text/html; charset=utf-8",
                                  {"Content-Security-Policy": csp, "X-Frame-Options": "SAMEORIGIN"})
            parts = path.split("/")
            if len(parts) == 4 and parts[1] == "pdf" and (pdf := self.app.sheet(parts[2], parts[3])):
                disp = "attachment" if query == "dl=1" else "inline"
                return self._send(200, pdf.read_bytes(), "application/pdf",
                                  {"Content-Disposition": f'{disp}; filename="{pdf.name}"',
                                   # Chrome won't show a sandboxed PDF, so limit framing instead; the PDF is
                                   # printed by our own Chromium from a page that can't run scripts
                                   "Content-Security-Policy": "frame-ancestors 'self'",
                                   "X-Frame-Options": "SAMEORIGIN"})
            if len(parts) >= 2 and parts[1] == "pdf":
                return self._send(404, EXPIRED_PAGE.encode(), "text/html; charset=utf-8")
            self._send(404, b"Not found", "text/plain; charset=utf-8")
        except Exception:
            self.app.notifier.note("GET failed: " + traceback.format_exc())
            self._send(500, b"Something went wrong.", "text/plain; charset=utf-8")

    def do_POST(self):
        try:
            if self.path.partition("?")[0] != "/build":
                return self._send(404, b"Not found", "text/plain; charset=utf-8")
            ok, who = self._guard()
            if not ok:
                return
            if refusal := self._cross_site():
                self.close_connection = True
                return self._json(refusal, {"status": "problem", "fixable": False, "message": NOT_A_LIST})
            self.app.sweep()
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._json(400, {"status": "problem", "fixable": True, "message": NOT_A_LIST})
            if n < 0:
                return self._json(400, {"status": "problem", "fixable": True, "message": NOT_A_LIST})
            if n > MAX_BODY:
                self.close_connection = True
                if n <= MAX_DRAIN:   # read it so the browser sees the answer, not a broken upload
                    while n > 0 and (chunk := self.rfile.read(min(n, 65536))):
                        n -= len(chunk)
                return self._json(413, {"status": "problem", "fixable": True, "message": TOO_MUCH})
            try:
                payload = json.loads(self.rfile.read(n))
            except (ValueError, RecursionError, UnicodeDecodeError):
                return self._json(400, {"status": "problem", "fixable": True, "message": NOT_A_LIST})
            code, data = self.app.handle_build(payload, who, self.client_address[0])
            self._json(code, data)
        except Exception:
            self.app.notifier.note("POST failed: " + traceback.format_exc())
            self._json(500, {"status": "problem", "fixable": False, "message": OUR_SIDE})

    def _cross_site(self) -> int | None:
        """Refuse what another site could make a signed-in browser send: anything but JSON from this origin.
        Requiring application/json forces a CORS preflight, which this server never answers."""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return 415
        site = self.headers.get("Sec-Fetch-Site")
        if site is not None and site != "same-origin":
            return 403
        origin, host = self.headers.get("Origin"), self.headers.get("Host", "")
        if origin is not None and origin not in (f"https://{host}", f"http://{host}"):
            return 403
        return None

    def log_message(self, fmt, *args):
        self.app.notifier.note(f"{self.client_address[0]} {fmt % args}")


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app: App, addr):
        self.app = app
        super().__init__(addr, Handler)


def make_server(app: App, host: str, port: int) -> ThreadingHTTPServer:
    return _Server(app, (host, port))


def _cache_date(ref: str) -> str | None:
    meta = _cache() / "aos-data" / ref.replace("/", "_") / "meta.json"
    try:
        data = json.loads(meta.read_text())
    except (OSError, ValueError):
        return None
    return data.get("date") or data.get("fetched")


def _harden_process() -> None:
    """Mark this process undumpable (Linux), so its memory and /proc/<pid>/environ, which hold the ntfy
    token, can't be read by Chromium or anything else running as the same user."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0)   # PR_SET_DUMPABLE, 0
    except (OSError, AttributeError):
        pass


def _reap_orphans() -> None:
    """As PID 1 in a container (no init, so the token isn't left readable in an init process's environment),
    Chromium helpers orphaned by a killed run become ours to reap."""
    if os.getpid() != 1:
        return
    while True:
        try:
            pid, _status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


def serve(host: str = "127.0.0.1", port: int = 8080, verifier: AccessVerifier | None = None) -> None:
    _harden_process()
    if os.getpid() == 1:   # PID 1 ignores SIGTERM unless it says otherwise; let docker stop work
        signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
    notifier = Notifier.from_env()
    app = App(notifier=notifier, verifier=verifier, sheets_alerts=os.environ.get("NTFY_SHEETS") == "1")
    DataWatch(notifier, lambda: _config().get("ref", "main"), _cache_date).start()
    server = make_server(app, host, port)
    print(f"Cheat sheet maker on http://{host}:{server.server_address[1]}/", flush=True)
    server.serve_forever()
