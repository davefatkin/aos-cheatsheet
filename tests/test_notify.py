import pytest

import aoscs.notify as notify
from aoscs.notify import Notifier


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def recorder():
    sent = []

    def send(url, title, message, token):
        sent.append((url, title, message, token))
    return sent, send


def test_no_url_logs_only():
    logs = []
    assert Notifier(None, log=logs.append).alert("t", "m") is False
    assert logs == ["alert: t: m"]


def test_posts_with_bearer_token():
    sent, send = recorder()
    assert Notifier("https://push.example/topic", "tk_x", send=send, log=lambda s: None).alert("t", "m") is True
    assert sent == [("https://push.example/topic", "t", "m", "tk_x")]


def test_repeats_within_window_post_once():
    sent, send = recorder()
    clock = Clock()
    n = Notifier("https://push.example/topic", send=send, clock=clock, log=lambda s: None)
    assert n.alert("t", "m") is True
    clock.t = 10
    assert n.alert("t", "m") is False
    clock.t = 3601
    assert n.alert("t", "m") is True
    assert len(sent) == 2


def test_dedupe_false_always_posts():
    sent, send = recorder()
    n = Notifier("https://push.example/topic", send=send, log=lambda s: None)
    n.alert("t", "m", dedupe=False)
    n.alert("t", "m", dedupe=False)
    assert len(sent) == 2


def test_send_failure_is_quiet():
    logs = []

    def send(*a):
        raise OSError("down")
    assert Notifier("https://push.example/topic", send=send, log=logs.append).alert("t", "m") is False
    assert any("down" in line for line in logs)


def test_default_send_sets_headers(monkeypatch):
    seen = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b""

    def urlopen(req, timeout=None):
        seen["req"], seen["timeout"] = req, timeout
        return Resp()

    monkeypatch.setattr(notify.urllib.request, "urlopen", urlopen)
    assert Notifier("https://push.example/topic", "tk_x", log=lambda s: None).alert("Title here", "body") is True
    req = seen["req"]
    assert req.get_method() == "POST" and req.data == b"body" and seen["timeout"] == 10
    assert req.get_header("Title") == "Title here" and req.get_header("Authorization") == "Bearer tk_x"


def test_log_lines_cannot_be_forged():
    logs = []
    Notifier(None, log=logs.append).alert("t", "name\nalert: fake: line\x1b[31m")
    assert len(logs) == 1 and "\n" not in logs[0] and "\x1b" not in logs[0]


def test_title_header_has_no_line_breaks(monkeypatch):
    sent, send = recorder()
    Notifier("https://push.example/topic", send=send, log=lambda s: None).alert("a\r\nX-Evil: 1", "m")
    assert "\r" not in sent[0][1] and "\n" not in sent[0][1]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x/y", "push.example/topic"])
def test_only_http_urls(url):
    with pytest.raises(ValueError):
        Notifier(url)


def test_from_env(monkeypatch):
    monkeypatch.delenv("NTFY_URL", raising=False)
    monkeypatch.delenv("NTFY_TOKEN", raising=False)
    assert Notifier.from_env().url is None
    monkeypatch.setenv("NTFY_URL", "https://push.example/topic")
    monkeypatch.setenv("NTFY_TOKEN", "tk_y")
    n = Notifier.from_env()
    assert (n.url, n.token) == ("https://push.example/topic", "tk_y")


def test_note_logs_one_line_without_alerting():
    logs, sent = [], []
    Notifier("https://push.example/topic", send=lambda *a: sent.append(a), log=logs.append).note("a\nb")
    assert logs == ["a\\nb"] and sent == []


def test_default_log_flushes(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: calls.append(k))
    Notifier(None).note("x")
    assert calls and calls[0].get("flush") is True


def test_failed_send_does_not_use_up_the_window():
    sent, fail = [], [True]

    def send(*a):
        if fail[0]:
            raise OSError("down")
        sent.append(a)
    n = Notifier("https://push.example/topic", send=send, log=lambda s: None)
    assert n.alert("t", "m") is False
    fail[0] = False
    assert n.alert("t", "m") is True and len(sent) == 1


def test_burst_limit_then_one_held_back_notice():
    sent, send = recorder()
    clock = Clock()
    n = Notifier("https://push.example/topic", send=send, clock=clock, log=lambda s: None)
    results = [n.alert("t", f"m{i}", limited=True) for i in range(15)]
    assert results.count(True) == 10
    assert len(sent) == 11 and "held back" in sent[-1][2]
    clock.t = 601
    assert n.alert("t", "later", limited=True) is True


def test_seen_is_pruned():
    sent, send = recorder()
    clock = Clock()
    n = Notifier("https://push.example/topic", send=send, clock=clock, window_s=10, log=lambda s: None)
    for i in range(5):
        n.alert("t", f"m{i}")
    clock.t = 1000
    n.alert("t", "new")
    assert len(n._seen) == 1


def test_background_does_not_wait_for_a_slow_server():
    import threading
    import time as _t
    gate, sent = threading.Event(), []

    def slow(*a):
        gate.wait(5)
        sent.append(a)
    n = Notifier("https://push.example/topic", send=slow, log=lambda s: None, background=True)
    start = _t.time()
    assert n.alert("t", "m") is True
    assert _t.time() - start < 0.5
    gate.set()
    deadline = _t.time() + 5
    while not sent and _t.time() < deadline:
        _t.sleep(0.01)
    assert len(sent) == 1


def test_background_queue_full_drops_and_logs():
    import threading
    gate, logs = threading.Event(), []
    n = Notifier("https://push.example/topic", send=lambda *a: gate.wait(5), log=logs.append, background=True,
                 max_queue=2)
    for i in range(6):
        n.alert("t", f"m{i}")
    gate.set()
    assert any("dropped" in line for line in logs)


def test_wait_sends_now_even_in_background_mode():
    sent, send = recorder()
    n = Notifier("https://push.example/topic", send=send, log=lambda s: None, background=True)
    assert n.alert("t", "m", wait=True) is True and len(sent) == 1


def test_from_env_sends_in_background(monkeypatch):
    monkeypatch.setenv("NTFY_URL", "https://push.example/topic")
    assert Notifier.from_env().background is True


def test_odd_unicode_is_safe_to_log():
    logs = []
    n = Notifier(None, log=logs.append)
    n.alert("t", "a\ud800b\x9b[31mc\u2028d\x85e")
    n.note("x\ud800")
    assert all(s.encode("utf-8") for s in logs)
    assert not any(ch in "".join(logs) for ch in ("\x9b", "\u2028", "\x85"))


def test_default_print_survives_unencodable_text(capsys):
    from aoscs.notify import _print
    _print("a\ud800b")
    assert "a" in capsys.readouterr().out


def test_watch_alerts_are_not_held_back_by_member_alerts():
    sent, send = recorder()
    n = Notifier("https://push.example/topic", send=send, log=lambda s: None)
    for i in range(12):
        n.alert("Sheet made", f"list {i}", dedupe=False, limited=True)
    assert n.alert("aos-data ref gone", "ref 'x' no longer exists") is True
    assert sent[-1][1] == "aos-data ref gone"


def test_held_back_notice_does_not_block_in_background():
    import threading
    import time as _t
    gate = threading.Event()
    n = Notifier("https://push.example/topic", send=lambda *a: gate.wait(5), log=lambda s: None,
                 background=True, burst=1)
    n.alert("Sheet made", "a", dedupe=False, limited=True)
    start = _t.time()
    n.alert("Sheet made", "b", dedupe=False, limited=True)
    assert _t.time() - start < 0.5
    gate.set()


def test_requests_name_the_app_not_python(monkeypatch):
    import aoscs
    seen = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b""

    def urlopen(req, timeout=None):
        seen["ua"] = req.get_header("User-agent")
        return Resp()
    monkeypatch.setattr(notify.urllib.request, "urlopen", urlopen)
    Notifier("https://push.example/topic", "tk_x", log=lambda s: None).alert("t", "m")
    assert seen["ua"] == aoscs.USER_AGENT and seen["ua"].startswith("aos-cheatsheet/")
