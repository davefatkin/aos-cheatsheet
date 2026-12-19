"""Push alerts to an ntfy topic, so whoever runs the web page hears about problems."""
from __future__ import annotations

from aoscs import USER_AGENT

import os
import queue
import re
import threading
import time
import urllib.request
from collections import deque

TIMEOUT = 10  # seconds; a slow ntfy server must never hold up a build
# C0 and C1 controls, DEL, line and paragraph separators, and lone surrogates
_SHORT = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")


def _one_line(text: str) -> str:
    """Escape line breaks, control characters, and lone surrogates, so text can't forge log lines or headers."""
    def esc(m):
        c = m.group()
        return _SHORT.get(c) or (f"\\x{ord(c):02x}" if ord(c) < 0x100 else f"\\u{ord(c):04x}")
    return _UNSAFE.sub(esc, str(text))


def _print(line: str) -> None:
    # in a container stdout is a pipe; flush so the log keeps up. Never let an odd character stop a request.
    print(line.encode("utf-8", "backslashreplace").decode("utf-8"), flush=True)


def _post(url: str, title: str, message: str, token: str | None) -> None:
    headers = {"Title": title, "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=message.encode("utf-8", "replace"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        r.read()


class Notifier:
    """Logs every alert and posts it to ntfy: a repeat within window_s is sent once, at most `burst` posts
    go out per `burst_window_s` (then one "held back" notice), and with background=True posts are sent
    from a worker thread through a bounded queue, so a slow ntfy server never holds up a request."""

    def __init__(self, url: str | None, token: str | None = None, *, send=None, window_s: float = 3600,
                 clock=time.time, log=_print, background: bool = False, max_queue: int = 100, burst: int = 10,
                 burst_window_s: float = 600):
        if url and not re.match(r"^https?://[^/]", url):
            raise ValueError("NTFY_URL must be an http or https address")
        self.url, self.token = url or None, token or None
        self.background = background
        self._send = send or _post
        self._window, self._clock, self._log_fn = window_s, clock, log
        self._burst, self._burst_window = burst, burst_window_s
        self._seen: dict[str, float] = {}
        self._posts: deque = deque()
        self._held_notice_at = float("-inf")
        self._lock = threading.Lock()
        self._queue: queue.Queue | None = None
        if background and self.url:
            self._queue = queue.Queue(maxsize=max_queue)
            threading.Thread(target=self._worker, name="ntfy", daemon=True).start()

    @classmethod
    def from_env(cls) -> "Notifier":
        return cls(os.environ.get("NTFY_URL"), os.environ.get("NTFY_TOKEN"), background=True)

    def _log(self, line: str) -> None:
        try:
            self._log_fn(line)
        except Exception:   # logging must never break the request that logged
            pass

    def note(self, text: str) -> None:
        """Log a line without alerting; control characters are escaped."""
        self._log(_one_line(text))

    def _post(self, title: str, message: str, key: str | None) -> bool:
        try:
            self._send(self.url, title, message, self.token)
        except Exception as e:  # an alert must never break the request that raised it
            self._log(f"alert not sent ({type(e).__name__}: {_one_line(str(e))[:200]})")
            return False
        if key is not None:
            with self._lock:
                now = self._clock()
                self._seen = {k: t for k, t in self._seen.items() if now - t < self._window}
                self._seen[key] = now
        return True

    def _worker(self) -> None:
        while True:
            title, message, key = self._queue.get()
            self._post(title, message, key)

    def _take_burst_slot(self) -> str | None:
        """None if this post may go out; otherwise "notice" (send the one-off held-back notice) or "held"."""
        now = self._clock()
        while self._posts and now - self._posts[0] >= self._burst_window:
            self._posts.popleft()
        if len(self._posts) < self._burst:
            self._posts.append(now)
            return None
        if now - self._held_notice_at >= self._burst_window:
            self._held_notice_at = now
            return "notice"
        return "held"

    def alert(self, title: str, message: str, *, key: str | None = None, dedupe: bool = True,
              wait: bool = False, limited: bool = False) -> bool:
        """limited=True for alerts that club members can set off (unmatched names, sheets made): those share
        the burst limit, so they can never crowd out alerts about the data or the server."""
        title = _one_line(title)
        self._log(f"alert: {title}: {_one_line(message)}")
        if not self.url:
            return False
        k = (key or title + "\0" + message) if dedupe else None
        with self._lock:
            if k is not None and self._clock() - self._seen.get(k, float("-inf")) < self._window:
                return False
            held = self._take_burst_slot() if limited else None
        if held:
            if held == "notice":
                notice = ("Alerts held back", "Too many alerts in a short time, so some were held back. They're in "
                          "the log.", None)
                if self._queue is not None:
                    try:
                        self._queue.put_nowait(notice)
                    except queue.Full:
                        pass
                else:
                    self._post(*notice)
            self._log("alert held back (too many alerts)")
            return False
        if self._queue is not None and not wait:
            try:
                self._queue.put_nowait((title, message, k))
            except queue.Full:
                self._log("alert dropped (queue full)")
                return False
            return True
        return self._post(title, message, k)
