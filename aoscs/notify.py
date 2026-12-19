"""Push alerts to an ntfy topic, so whoever runs the web page hears about problems."""
from __future__ import annotations

import os
import re
import threading
import time
import urllib.request

TIMEOUT = 10  # seconds; a slow ntfy server must never hold up a build


def _one_line(text: str) -> str:
    """Escape line breaks and other control characters, so text can't forge extra log lines or headers."""
    return re.sub(r"[\x00-\x1f\x7f]", lambda m: repr(m.group())[1:-1], text)


def _print(line: str) -> None:
    print(line, flush=True)   # in a container stdout is a pipe; flush so the log keeps up


def _post(url: str, title: str, message: str, token: str | None) -> None:
    headers = {"Title": title}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=message.encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        r.read()


class Notifier:
    def __init__(self, url: str | None, token: str | None = None, *, send=None, window_s: float = 3600,
                 clock=time.time, log=_print):
        if url and not re.match(r"^https?://[^/]", url):
            raise ValueError("NTFY_URL must be an http or https address")
        self.url, self.token = url or None, token or None
        self._send = send or _post
        self._window, self._clock, self._log = window_s, clock, log
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "Notifier":
        return cls(os.environ.get("NTFY_URL"), os.environ.get("NTFY_TOKEN"))

    def note(self, text: str) -> None:
        """Log a line without alerting; control characters are escaped."""
        self._log(_one_line(text))

    def alert(self, title: str, message: str, *, key: str | None = None, dedupe: bool = True) -> bool:
        title = _one_line(title)
        self._log(f"alert: {title}: {_one_line(message)}")
        if not self.url:
            return False
        if dedupe:
            k, now = key or title + "\0" + message, self._clock()
            with self._lock:
                if now - self._seen.get(k, float("-inf")) < self._window:
                    return False
                self._seen[k] = now
        try:
            self._send(self.url, title, message, self.token)
        except Exception as e:  # an alert must never break the request that raised it
            self._log(f"alert not sent ({type(e).__name__}: {_one_line(str(e))})")
            return False
        return True
