import io
import threading
import time
import urllib.error

from aoscs.datawatch import COMMIT_URL, COMPARE_URL, DataWatch, check_ref
from aoscs.notify import Notifier
from aoscs.source_aosdata import REPO

REF = "christmas-countdown-2026"


def http_error(code):
    return urllib.error.HTTPError("https://api.github.com/x", code, "err", {}, io.BytesIO(b""))


def fake(responses, calls=None):
    def get_json(url):
        if calls is not None:
            calls.append(url)
        r = responses[url]
        if isinstance(r, Exception):
            raise r
        return r
    return get_json


def urls(ref=REF):
    return COMMIT_URL.format(repo=REPO, ref=ref), COMPARE_URL.format(repo=REPO, ref=ref)


def watch(responses, ref=REF, cache_date="2026-12-14", calls=None):
    sent = []
    n = Notifier("https://push.example/topic", send=lambda *a: sent.append(a), log=lambda s: None)
    w = DataWatch(n, lambda: ref, lambda r: cache_date, get_json=fake(responses, calls))
    return w, sent


def test_ok_ref():
    c, cmp = urls()
    w, sent = watch({c: {}, cmp: {"ahead_by": 3}})
    assert w.tick().state == "ok" and sent == []


def test_gone_ref_alerts_with_cache_date():
    c, cmp = urls()
    w, sent = watch({c: http_error(404)})
    assert w.tick().state == "gone"
    assert len(sent) == 1 and f"'{REF}'" in sent[0][2] and "2026-12-14" in sent[0][2]


def test_gone_without_cache_says_so():
    c, _ = urls()
    w, sent = watch({c: http_error(422)}, cache_date=None)
    assert w.tick().state == "gone" and "no cached copy" in sent[0][2]


def test_merged_ref_alerts_once():
    c, cmp = urls()
    w, sent = watch({c: {}, cmp: {"ahead_by": 0}})
    assert w.tick().state == "merged" and w.tick().state == "merged"
    assert len(sent) == 1 and "main" in sent[0][2]


def test_main_skips_compare():
    calls = []
    c, cmp = urls("main")
    w, _ = watch({c: {}}, ref="main", calls=calls)
    assert w.tick().state == "ok" and cmp not in calls


def test_rate_limit_is_error_not_gone():
    c, _ = urls()
    w, sent = watch({c: http_error(403)})
    assert w.tick().state == "error" and sent == []


def test_three_failures_in_a_row_alert():
    c, cmp = urls()
    responses = {c: OSError("down"), cmp: {"ahead_by": 2}}
    w, sent = watch(responses)
    w.tick(), w.tick()
    assert sent == []
    w.tick()
    assert len(sent) == 1 and "failing" in sent[0][1]
    responses[c] = {}
    assert w.tick().state == "ok"
    responses[c] = OSError("down")
    w.tick()
    assert len(sent) == 1


def test_odd_ref_is_never_put_in_a_url():
    calls = []
    for ref in ("../../user", "a b", "x?y=1", ""):
        w, sent = watch({}, ref=ref, calls=calls)
        assert w.tick().state == "error"
    assert calls == []


def test_start_ticks_immediately():
    c, cmp = urls()
    calls = []
    w, _ = watch({c: {}, cmp: {"ahead_by": 1}}, calls=calls)
    t = w.start(interval_s=3600)
    deadline = time.time() + 1
    while c not in calls and time.time() < deadline:
        time.sleep(0.01)
    assert c in calls and t.daemon and isinstance(t, threading.Thread)


def test_check_ref_default_get_json_sends_github_accept(monkeypatch):
    import aoscs.datawatch as dw
    seen = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        seen[req.full_url] = (req.get_header("Accept"), timeout)
        seen["ua"] = req.get_header("User-agent")
        return Resp(b'{"ahead_by": 5}')

    monkeypatch.setattr(dw.urllib.request, "urlopen", urlopen)
    assert check_ref(REF).state == "ok"
    c, _ = urls()
    assert seen[c] == ("application/vnd.github+json", 30)
    assert seen["ua"].startswith("aos-cheatsheet/")


def flaky_watch(responses):
    sent, fail = [], [True]

    def send(*a):
        if fail[0]:
            raise OSError("ntfy down")
        sent.append(a)
    n = Notifier("https://push.example/topic", send=send, log=lambda s: None, background=True)
    return DataWatch(n, lambda: REF, lambda r: "2026-12-14", get_json=fake(responses)), sent, fail


def test_merged_alert_retried_when_ntfy_was_down():
    c, cmp = urls()
    w, sent, fail = flaky_watch({c: {}, cmp: {"ahead_by": 0}})
    w.tick()
    assert sent == []
    fail[0] = False
    w.tick()
    assert len(sent) == 1 and "merged" in sent[0][1]
    w.tick()
    assert len(sent) == 1


def test_failing_alert_retried_after_the_third_failure():
    c, cmp = urls()
    w, sent, fail = flaky_watch({c: OSError("down"), cmp: {}})
    for _ in range(3):
        w.tick()
    assert sent == []
    fail[0] = False
    w.tick()
    assert len(sent) == 1 and "failing" in sent[0][1]
