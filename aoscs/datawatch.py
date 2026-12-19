"""Watch the aos-data ref the server builds from, and say so when it's gone or merged into main.

A build only downloads aos-data when its copy is a week old, and a failed download quietly uses the
cache, so without this nobody would notice the configured branch had been deleted.
"""
from __future__ import annotations

from aoscs import USER_AGENT

import json
import re
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

from aoscs.notify import Notifier
from aoscs.source_aosdata import REPO

COMMIT_URL = "https://api.github.com/repos/{repo}/commits/{ref}"
COMPARE_URL = "https://api.github.com/repos/{repo}/compare/main...{ref}"
TIMEOUT = 30
FAILS_BEFORE_ALERT = 3
_REF = re.compile(r"^[A-Za-z0-9._/-]+$")


@dataclass
class RefStatus:
    state: str        # "ok" | "gone" | "merged" | "error"
    detail: str = ""


def _get_json(url: str):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read())


def check_ref(ref: str, get_json=None) -> RefStatus:
    get_json = get_json or _get_json
    if not _REF.match(ref or "") or ".." in ref:
        return RefStatus("error", f"ref {ref!r} isn't a branch, tag, or commit name")
    try:
        get_json(COMMIT_URL.format(repo=REPO, ref=ref))
        if ref == "main":
            return RefStatus("ok")
        ahead = get_json(COMPARE_URL.format(repo=REPO, ref=ref)).get("ahead_by")
    except urllib.error.HTTPError as e:
        if e.code in (404, 422):
            return RefStatus("gone", f"HTTP {e.code}")
        return RefStatus("error", f"HTTP {e.code}")
    except (OSError, ValueError, AttributeError) as e:
        return RefStatus("error", f"{type(e).__name__}: {e}")
    return RefStatus("merged") if ahead == 0 else RefStatus("ok")


class DataWatch:
    def __init__(self, notifier: Notifier, ref_fn: Callable[[], str], cache_date_fn: Callable[[str], str | None],
                 *, get_json=None):
        self.notifier, self.ref_fn, self.cache_date_fn = notifier, ref_fn, cache_date_fn
        self.get_json = get_json
        self._fails = 0
        self._merged_sent: set[str] = set()

    def tick(self) -> RefStatus:
        ref = self.ref_fn()
        status = check_ref(ref, self.get_json)
        if status.state == "error":
            self._fails += 1
            if self._fails >= FAILS_BEFORE_ALERT:
                self.notifier.alert("aos-data check failing",
                                    f"Couldn't check aos-data ref {ref!r} {self._fails} times in a row: {status.detail}",
                                    key=f"failing:{ref}", wait=True)
            else:
                self.notifier.note(f"aos-data check for {ref!r} failed: {status.detail}")
            return status
        self._fails = 0
        if status.state == "gone":
            when = self.cache_date_fn(ref)
            copy = f"the cached copy from {when}" if when else "no cached copy"
            self.notifier.alert("aos-data ref gone",
                                f"aos-data ref '{ref}' no longer exists; sheets are being built from {copy}. "
                                "Set ref in config.toml.", key=f"gone:{ref}", wait=True)
        elif status.state == "merged" and ref not in self._merged_sent:
            sent = self.notifier.alert("aos-data ref merged",
                                       f"aos-data ref '{ref}' looks merged into main; ref in config.toml can move to "
                                       "main.", wait=True)
            if sent or not self.notifier.url:   # try again next tick if ntfy didn't take it
                self._merged_sent.add(ref)
        return status

    def start(self, interval_s: float = 86400) -> threading.Thread:
        stop = threading.Event()

        def loop():
            while True:
                try:
                    self.tick()
                except Exception as e:  # the watch must outlive any one bad check
                    self.notifier.note(f"aos-data check crashed: {type(e).__name__}: {e}")
                if stop.wait(interval_s):
                    return

        t = threading.Thread(target=loop, name="aos-data-watch", daemon=True)
        t.stop = stop
        t.start()
        return t
