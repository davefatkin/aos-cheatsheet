import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import aoscs.cli as cli
import aoscs.web as web
from aoscs.access import AccessError
from aoscs.build import BuildResult
from aoscs.fit import FitResult
from aoscs.notify import Notifier
from aoscs.resolve import Unresolved

GOOD = "Lorem List 500/2000 pts\n\nTestfaction\n"


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class Verifier:
    """Stands in for AccessVerifier: token "ok:<email>" passes, anything else fails."""

    def verify(self, token):
        if token and token.startswith("ok:"):
            return {"email": token[3:]}
        raise AccessError("bad token")


def ok_result(opts, name="Lorem List", overflow=False, **kw):
    pdf = Path(opts.out_dir) / "lorem-list.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.4 lorem")
    fitted = FitResult(pdf, pdf.with_suffix(".html"), 2, 7.0, 3 if overflow else 2, overflow)
    return BuildResult("ok", name=name, faction="Testfaction", fitted=fitted, ref="main", **kw)


class Harness:
    def __init__(self, tmp_path, build_fn=None, verifier=None, clock=None, **kw):
        self.calls, self.sent, self.logs = [], [], []

        def default(text, opts):
            return ok_result(opts)

        fn = build_fn or default

        def build_fn_wrapped(text, opts):
            self.calls.append((text, opts))
            return fn(text, opts)

        self.notifier = Notifier("https://push.example/topic", send=lambda *a: self.sent.append(a),
                                 log=self.logs.append)
        self.clock = clock or Clock()
        self.app = web.App(build_fn=build_fn_wrapped, notifier=self.notifier, verifier=verifier,
                           workdir=tmp_path / "work", clock=self.clock, **kw)
        self.server = web.make_server(self.app, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def request(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        conn.request(method, "/" + path.lstrip("/"), body=data, headers=headers or {})
        r = conn.getresponse()
        out = (r.status, dict(r.getheaders()), r.read())
        conn.close()
        return out

    def build(self, payload=None, headers=None):
        payload = {"list": GOOD} if payload is None else payload
        status, hdrs, body = self.request("POST", "build", payload, headers)
        return status, json.loads(body)

    def close(self):
        self.server.shutdown()


@pytest.fixture
def local(tmp_path, monkeypatch):
    d = tmp_path / "local"
    d.mkdir()
    monkeypatch.setenv("AOSCS_LOCAL", str(d))
    monkeypatch.setenv("AOSCS_CACHE", str(tmp_path / "cache"))
    return d


@pytest.fixture
def h(tmp_path, local):
    harness = Harness(tmp_path)
    yield harness
    harness.close()


def test_page_has_core_box_only_with_core_rules(tmp_path, local):
    hh = Harness(tmp_path)
    try:
        status, _, body = hh.request("GET", "")
        assert status == 200 and b'id="core"' not in body and b"{{CORE_BOX}}" not in body
        (local / "core-rules.md").write_text("### LOREM\n")
        body = hh.request("GET", "")[2]
        assert b'id="core" checked' in body
        (local / "config.toml").write_text("core = false\n")
        body = hh.request("GET", "")[2]
        assert b'id="core"' in body and b'id="core" checked' not in body
    finally:
        hh.close()


def test_healthz(h):
    assert h.request("GET", "healthz")[:1] == (200,)


def test_build_ok_then_download(h):
    status, r = h.build()
    assert status == 200 and r["status"] == "ok" and r["url"].startswith("pdf/")
    status, hdrs, body = h.request("GET", r["url"])
    assert status == 200 and body == b"%PDF-1.4 lorem" and hdrs["Content-Type"] == "application/pdf"
    assert hdrs["Content-Disposition"].startswith("inline")
    assert h.request("GET", r["url"] + "?dl=1")[1]["Content-Disposition"].startswith("attachment")
    assert all(hdrs.get("X-Content-Type-Options") == "nosniff" for hdrs in [hdrs])


def test_unmatched_items_flags(tmp_path, local):
    def fn(text, opts):
        return BuildResult("unmatched", faction="Testfaction", unmatched=[
            Unresolved("unit", "Lorem Unit", ["Test Hero"]),
            Unresolved("formation", "Lorem Formation", []),
            Unresolved("enhancement", "Twin Trait", ["ambiguous: 'Twin Trait' has two different texts"])])
    hh = Harness(tmp_path, fn)
    try:
        _, r = hh.build()
        unit, form, enh = r["items"]
        assert unit["can_leave_off"] and unit["candidates"] == ["Test Hero"] and not unit["ambiguous"]
        assert not form["can_leave_off"]
        assert enh["ambiguous"] and enh["candidates"] == [] and enh["can_leave_off"]
        assert len([s for s in hh.sent if s[1] == "Unmatched name"]) == 3
    finally:
        hh.close()


@pytest.mark.parametrize("result,fixable", [
    (BuildResult("no_faction", errors=["x"]), True),
    (BuildResult("overrides", errors=["override x not found"]), False),
    (BuildResult("no_data", errors=["down"]), False),
    (RuntimeError("boom"), False),
])
def test_problem_messages(tmp_path, local, result, fixable):
    def fn(text, opts):
        if isinstance(result, Exception):
            raise result
        return result
    hh = Harness(tmp_path, fn)
    try:
        status, r = hh.build()
        assert status == 200 and r["status"] == "problem" and r["fixable"] is fixable
        if fixable:
            assert "Paste the whole export" in r["message"]
        else:
            assert "Dave has been told" in r["message"]
            assert len([s for s in hh.sent if s[1] == "Sheet maker problem"]) == 1
            assert "boom" not in r["message"] and "Traceback" not in json.dumps(r)
    finally:
        hh.close()


def test_too_large_body_is_413_json(h):
    status, _, body = h.request("POST", "build", raw=b"x" * 200_001, headers={"Content-Type": "application/json"})
    assert status == 413 and json.loads(body)["message"].startswith("That's too much text")
    assert h.calls == []


def test_not_a_list_is_a_message(tmp_path, local, fx_data, monkeypatch):
    from aoscs import build
    monkeypatch.setattr(build.source_aosdata, "fetch", lambda ref, cache, refresh=False: fx_data)

    def real(text, opts):
        return build.run(text, opts, fetch=lambda ref, cache, refresh=False: fx_data)
    hh = Harness(tmp_path, real)
    try:
        status, r = hh.build({"list": "hello"})
        assert status == 200 and r["status"] == "problem" and r["fixable"]
        assert "Paste the whole export" in r["message"]
    finally:
        hh.close()


def test_expired_link_page(h):
    _, r = h.build()
    assert h.request("GET", r["url"])[0] == 200
    status, _, body = h.request("GET", "pdf/AAAAAAAAAAAAAAAA/lorem-list.pdf")
    assert status == 404 and b"This sheet has expired." in body
    h.clock.t += 3601
    status, _, body = h.request("GET", r["url"])
    assert status == 404 and b"This sheet has expired." in body


def test_two_builds_same_name_both_kept(tmp_path, local):
    def slow(text, opts):
        time.sleep(0.2)
        return ok_result(opts)
    hh = Harness(tmp_path, slow)
    try:
        results = []
        ts = [threading.Thread(target=lambda: results.append(hh.build()[1])) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        urls = {r["url"] for r in results}
        assert len(urls) == 2
        assert all(hh.request("GET", u)[0] == 200 for u in urls)
    finally:
        hh.close()


def test_overflow_offers_only_options_that_were_on(tmp_path, local):
    largest = [("Warscrolls (--no-warscrolls)", 4000), ("Hero Phase", 3000), ("Battle Tactics (--no-tactics)", 900)]

    def fn(text, opts):
        return ok_result(opts, overflow=True, largest=largest)
    hh = Harness(tmp_path, fn)
    try:
        (local / "core-rules.md").write_text("### LOREM\n")
        _, r = hh.build({"list": GOOD, "tactics": False, "core": True, "warscrolls": True})
        assert [o["option"] for o in r["offer"]] == ["warscrolls", "core"]
        _, r = hh.build({"list": GOOD, "tactics": True, "core": False, "warscrolls": True})
        assert [o["option"] for o in r["offer"]] == ["warscrolls", "tactics"]
    finally:
        hh.close()


def test_sheet_alerts_toggle_and_who(tmp_path, local):
    hh = Harness(tmp_path, verifier=Verifier())
    try:
        hh.build(headers={"Cf-Access-Jwt-Assertion": "ok:lorem@example.com"})
        assert not [s for s in hh.sent if s[1] == "Sheet made"]
    finally:
        hh.close()
    hh = Harness(tmp_path, verifier=Verifier(), sheets_alerts=True)
    try:
        hh.build(headers={"Cf-Access-Jwt-Assertion": "ok:lorem@example.com",
                          "Cf-Access-Authenticated-User-Email": "forged@example.com"})
        made = [s for s in hh.sent if s[1] == "Sheet made"]
        assert len(made) == 1 and "by lorem@example.com" in made[0][2] and "forged" not in made[0][2]
    finally:
        hh.close()


def test_access_required_on_every_route_but_healthz(tmp_path, local):
    hh = Harness(tmp_path, verifier=Verifier())
    try:
        _, r = hh.build(headers={"Cf-Access-Jwt-Assertion": "ok:lorem@example.com"})
        hh.calls.clear()
        for method, path in (("GET", ""), ("POST", "build"), ("GET", r["url"])):
            status = hh.request(method, path, {"list": GOOD} if method == "POST" else None,
                                {"Cf-Access-Jwt-Assertion": "forged"})[0]
            assert status == 403, path
            assert hh.request(method, path, {"list": GOOD} if method == "POST" else None)[0] == 403
        assert hh.calls == []
        assert hh.request("GET", "healthz")[0] == 200
    finally:
        hh.close()


def test_serve_refuses_without_access_settings(monkeypatch, local, capsys):
    monkeypatch.delenv("ACCESS_TEAM_DOMAIN", raising=False)
    monkeypatch.delenv("ACCESS_AUD", raising=False)
    started = []

    class Stub:
        server_address = ("127.0.0.1", 0)

        def serve_forever(self):
            started.append(True)

    monkeypatch.setattr(web, "make_server", lambda app, host, port: Stub())
    monkeypatch.setattr(web, "DataWatch", lambda *a, **k: type("W", (), {"start": lambda self, **kw: None})())
    assert cli.main(["serve"]) != 0 and started == []
    assert "ACCESS_TEAM_DOMAIN" in capsys.readouterr().out
    assert cli.main(["serve", "--no-access-check"]) == 0 and started == [True]


def test_fell_back_alerts_once(tmp_path, local):
    def fn(text, opts):
        return ok_result(opts, fell_back="aos-data ref 'x' could not be downloaded; using cache")
    hh = Harness(tmp_path, fn)
    try:
        hh.build(), hh.build()
        assert len([s for s in hh.sent if s[1] == "aos-data download failed"]) == 1
    finally:
        hh.close()


def test_rejects_bad_shapes(h):
    deep = b"[" * 10000 + b"]" * 10000
    for raw in (b"not json", b"[1, 2]", json.dumps({"list": 5}).encode(),
                json.dumps({"list": GOOD, "picks": ["x"]}).encode(),
                json.dumps({"list": GOOD, "core": "yes"}).encode(),
                json.dumps({"list": GOOD, "leave_off": [{"kind": "unit"}]}).encode(), deep):
        status, _, body = h.request("POST", "build", raw=raw)
        assert status == 400 and json.loads(body)["message"] == "That didn't look like a list export.", raw[:30]
    assert h.calls == []


def test_size_limits(h):
    too_much = "That's too much text. Paste just the list export."
    over = [{"list": "x" * 20_001}, {"list": "a\n" * 501}, {"list": "y" * 301},
            {"list": GOOD, "notes": "n" * 2001}, {"list": GOOD, "picks": {f"n{i}": "v" for i in range(51)}},
            {"list": GOOD, "leave_off": [{"kind": "unit", "name": f"n{i}"} for i in range(51)]},
            {"list": GOOD, "picks": {"k" * 201: "v"}}]
    for p in over:
        status, r = h.build(p)
        assert r["status"] == "problem" and r["message"] == too_much, str(p)[:40]
    assert h.calls == []
    at = [{"list": ("y" * 299 + "\n") * 66}, {"list": "a\n" * 499 + "a"}, {"list": GOOD, "notes": "n" * 2000},
          {"list": GOOD, "picks": {f"n{i}": "v" for i in range(50)}}]
    for p in at:
        assert h.build(p)[1]["status"] == "ok", str(p)[:40]


def test_control_characters_stripped(h):
    h.build({"list": GOOD + "Lorem\x00Unit\x1b[31m\r\nNext\rLine\tTab", "notes": "a\x07b",
             "picks": {"Lo\x00rem": "Te\x1bst"}, "leave_off": [{"kind": "unit", "name": "x\x00y"}]})
    text, opts = h.calls[-1]
    assert "\x00" not in text and "\x1b" not in text and "\r" not in text
    assert "LoremUnit[31m\nNext\nLine\tTab" in text
    assert opts.notes == "ab" and opts.picks == {"Lorem": "Test"} and opts.leave_off == [("unit", "xy")]


def test_rate_limit_per_person(tmp_path, local):
    hh = Harness(tmp_path, verifier=Verifier())
    try:
        me = {"Cf-Access-Jwt-Assertion": "ok:me@example.com"}
        for _ in range(20):
            assert hh.build(headers=me)[1]["status"] == "ok"
        status, r = hh.build(headers=me)
        assert status == 429 and "a lot of sheets" in r["message"]
        assert hh.build(headers={"Cf-Access-Jwt-Assertion": "ok:you@example.com"})[1]["status"] == "ok"
        hh.clock.t += 601
        assert hh.build(headers=me)[1]["status"] == "ok"
    finally:
        hh.close()


def test_busy_when_queue_full(tmp_path, local):
    gate, started = threading.Event(), threading.Event()

    def blocking(text, opts):
        started.set()
        gate.wait(10)
        return ok_result(opts)
    hh = Harness(tmp_path, blocking)
    try:
        results = []
        threads = [threading.Thread(target=lambda: results.append(hh.build())) for _ in range(4)]
        threads[0].start()
        started.wait(5)
        for t in threads[1:]:
            t.start()
        deadline = time.time() + 5
        while hh.app.in_flight < 4 and time.time() < deadline:
            time.sleep(0.01)
        status, r = hh.build()
        assert status == 503 and "busy" in r["message"]
        gate.set()
        [t.join(10) for t in threads]
        assert sorted(s for s, _ in results) == [200, 200, 200, 200]
    finally:
        gate.set()
        hh.close()


def test_token_and_name_must_match(h):
    _, r = h.build()
    token, name = r["url"].split("/")[1:3]
    for path in ("pdf/../etc/passwd", "pdf/%2e%2e/%2e%2e/etc/passwd", f"pdf/{token[:15]}/{name}",
                 f"pdf/{token}/other.pdf", f"pdf/{token}/../{token}/{name}"):
        assert h.request("GET", path)[0] == 404, path


def test_pasted_text_never_in_headers(tmp_path, local):
    def fn(text, opts):
        return ok_result(opts, name="Lorem\r\nX-Evil: 1")
    hh = Harness(tmp_path, fn, sheets_alerts=True)
    try:
        status, hdrs, body = hh.request("POST", "build", {"list": GOOD})
        assert status == 200 and not any("evil" in k.lower() for k in hdrs)
        assert all("X-Evil" not in s[1] for s in hh.sent)
        assert all("\n" not in line for line in hh.logs)
    finally:
        hh.close()


def test_slow_clients_time_out():
    assert 0 < web.Handler.timeout <= 30


def test_serve_command_parses(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["serve", "--help"])
    assert e.value.code == 0 and "--port" in capsys.readouterr().out


PAGE_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; "
            "frame-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")


def test_page_is_relative_and_has_footer(h):
    status, hdrs, body = h.request("GET", "")
    page = body.decode()
    assert 'fetch("build"' in page
    assert "For your own games. Please don't post the sheets online." in page
    assert '"/build' not in page and '"/pdf/' not in page and "'/build" not in page


def test_page_has_no_html_sinks(h):
    status, hdrs, body = h.request("GET", "")
    page = body.decode()
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert sink not in page, sink
    assert hdrs["Content-Security-Policy"] == PAGE_CSP


def test_page_limits_match_the_server(h):
    page = h.request("GET", "")[2].decode()
    assert f'maxlength="{web.MAX_LIST_CHARS}"' in page and f'maxlength="{web.MAX_NOTES}"' in page


def test_pdf_framing_headers(h):
    _, r = h.build()
    hdrs = h.request("GET", r["url"])[1]
    assert hdrs["X-Frame-Options"] == "SAMEORIGIN" and hdrs["Content-Security-Policy"] == "frame-ancestors 'self'"
