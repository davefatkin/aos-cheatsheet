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
