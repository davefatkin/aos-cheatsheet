import shutil

import pytest

from aoscs.fit import candidates, find_chrome, fit, page_count

try:
    CHROME = find_chrome()
except RuntimeError:
    CHROME = None
needs_chrome = pytest.mark.skipif(CHROME is None or shutil.which("pdfinfo") is None, reason="no chromium/pdfinfo")

def _csp_meta():
    """The sheet's Content-Security-Policy blocks scripts; these layout probes are scripts, so they drop it."""
    from aoscs.render import CSP
    return f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'


LOREM = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore. " * 4


def doc(columns, font, paragraphs):
    body = "".join(f"<p>{i} {LOREM}</p>" for i in range(paragraphs))
    return (f"<!DOCTYPE html><html><head><style>@page {{ size: Letter; margin: 0.25in }}"
            f"body {{ margin: 0; font: {font}pt 'Nimbus Sans', sans-serif }}"
            f".sheet {{ columns: {columns}; column-fill: auto }} p {{ margin: 0 0 2pt }}</style></head>"
            f"<body><div class=\"sheet\">{body}</div></body></html>")


def test_candidates_order_and_pinning():
    c = candidates(None)
    assert c[0] == (2, 7.5) and c[6] == (2, 6.0) and c[7] == (3, 7.0) and c[-1] == (3, 6.0) and len(c) == 12
    assert candidates(3) == [(3, 7.0), (3, 6.75), (3, 6.5), (3, 6.25), (3, 6.0)]
    assert all(f >= 6.0 for _, f in c)


def test_find_chrome_env_override(tmp_path, monkeypatch):
    fake = tmp_path / "chrome"
    fake.write_text("#!/bin/sh\n")
    monkeypatch.setenv("CHROME_BIN", str(fake))
    assert find_chrome() == fake
    monkeypatch.setenv("CHROME_BIN", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="CHROME_BIN"):
        find_chrome()


@needs_chrome
def test_fit_small_doc_two_columns(tmp_path):
    r = fit(lambda c, f: doc(c, f, paragraphs=20), tmp_path / "s")
    assert (r.columns, r.font_pt, r.pages, r.overflow) == (2, 7.5, 1, False)
    assert r.pdf.exists() and page_count(r.pdf) == 1 and r.html.read_text().startswith("<!DOCTYPE html>")


@needs_chrome
def test_fit_steps_down_then_overflows_at_three_columns(tmp_path):
    seen = []

    def render(c, f):
        seen.append((c, f))
        return doc(c, f, paragraphs=400)

    r = fit(render, tmp_path / "s")
    assert r.overflow and r.columns == 3 and r.font_pt == 6.0 and r.pages > 2
    assert seen == candidates(None)


@needs_chrome
def test_pinned_columns(tmp_path):
    r = fit(lambda c, f: doc(c, f, paragraphs=20), tmp_path / "s", columns=3)
    assert r.columns == 3 and not r.overflow


@needs_chrome
def test_long_list_name_wraps_inside_the_page(tmp_path):
    import re
    import subprocess

    from aoscs.model import Sheet
    from aoscs.render import render_html

    name = "Lorem" + "ipsum" * 25   # one unbroken word, wider than the page
    sheet = Sheet(header={"name": name, "faction": "Testfaction", "points": "1980/2000"}, sections=[],
                  warscrolls=[], tactic_cards=[], notes=None, footer="f")
    r = fit(lambda c, f: render_html(sheet, c, f), tmp_path / "long")
    xml = subprocess.run(["pdftotext", "-bbox", "-f", "1", "-l", "1", str(r.pdf), "-"],
                         capture_output=True, text=True).stdout
    width = float(re.search(r'<page width="([\d.]+)"', xml).group(1))
    words = re.findall(r'xMax="([\d.]+)"[^>]*>([^<]*)<', xml)
    assert max(float(x) for x, _ in words) < width - 18 - 0.5     # inside the 0.25in margin
    assert "".join(w for _, w in words).count("ipsum") == 25      # nothing cut off


@pytest.mark.skipif(shutil.which("mutool") is None, reason="mutool (mupdf-tools) not installed")
def test_inline_labels_and_badges_keep_an_even_line_pitch(tmp_path):
    """Bold-italic labels, keywords and badges must not push lines apart."""
    import re
    import subprocess
    from collections import Counter

    from aoscs.model import Ability, Block, Entry, Section, Sheet
    from aoscs.render import render_html
    from aoscs.timing import parse_timing

    text = ("Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut "
            "labore et dolore **^^lorem^^** magna aliqua ut enim ad minim veniam quis nostrud ") * 3
    # a long label wraps, so the badge sits mid-paragraph where any extra height would show
    label = "LOREM IPSUM DOLOR SIT AMET CONSECTETUR ADIPISCING ELIT SED DO EIUSMOD TEMPOR INCIDIDUNT"
    entries = [Entry(label, Ability(name=f"Lorem {i}", label="Test Unit", timing=parse_timing("Any Hero Phase"),
                                    declare=text, effect="*Lorem note*: " + text), badge)
               for i, badge in enumerate(["1/turn (army)", "1 CP", None])]
    sheet = Sheet(header={"name": "Pitch"}, sections=[Section("hero", "Hero Phase", [Block("Any turn", entries)])],
                  warscrolls=[], tactic_cards=[], notes=None, footer="")
    # 7pt: at sizes like 7.5pt Chromium snaps baselines to whole pixels, which alternates the pitch
    r = fit(lambda c, f: render_html(sheet, 2, 7.0), tmp_path / "pitch", columns=2)
    xml = subprocess.run(["mutool", "draw", "-q", "-F", "stext", "-o", "-", str(r.pdf), "1"],
                         capture_output=True, text=True).stdout
    sizes = Counter()
    rows = set()
    for size, body in re.findall(r'<font name="[^"]*" size="([\d.]+)">(.*?)</font>', xml, re.S):
        for x, y, c in re.findall(r'<char quad="[^"]*" x="([\d.]+)" y="([\d.]+)"[^>]*c="([^"]*)"', body):
            if float(x) < 290 and c.strip():   # spaces next to a badge can sit off the line; nothing prints
                sizes[round(float(size), 1)] += 1
                rows.add((round(float(y), 2), round(float(size), 1)))
    body_size = sizes.most_common(1)[0][0]
    baselines = []
    for y in sorted({y for y, size in rows if size == body_size}):
        if not baselines or y - baselines[-1] > 0.2:   # within 0.2pt is the same line
            baselines.append(y)
    steps = [b - a for a, b in zip(baselines, baselines[1:]) if b - a < 9.5]   # lines within paragraphs
    assert steps and max(steps) - min(steps) < 0.2, [round(x, 2) for x in steps]


@needs_chrome
def test_badges_on_a_first_line_clear_the_heading_above(tmp_path):
    """A badge's shading reaches above its line; the heading must leave room so they never touch."""
    import json
    import re
    import subprocess

    from aoscs.model import Ability, Block, Entry, Section, Sheet
    from aoscs.render import render_html
    from aoscs.timing import parse_timing

    entries = [Entry("TEST UNIT", Ability(name="Lorem", label="T", timing=parse_timing("Any Hero Phase"),
                                          effect="Lorem ipsum dolor sit amet."), "1/turn (army)")]
    sheet = Sheet(header={"name": "Gap"}, sections=[Section("hero", "Hero Phase", [Block("Any turn", entries)]),
                                                     Section("always", "Always On", [Block("Always on", entries)])],
                  warscrolls=[], tactic_cards=[], notes=None, footer="")
    probe = """<script>
    const out = [];
    for (const h of document.querySelectorAll('h2, h3')) {
      const e = h.nextElementSibling; if (!e || !e.classList.contains('entry')) continue;
      const b = e.querySelector('.badge'); if (!b) continue;
      out.push((b.getClientRects()[0].top - h.getBoundingClientRect().bottom) * 0.75);
    }
    document.body.setAttribute('data-gaps', JSON.stringify(out));
    </script>"""
    page = tmp_path / "gap.html"
    page.write_text(render_html(sheet, 2, 7).replace(_csp_meta(), "").replace("</body>", probe + "</body>"))
    dom = subprocess.run([str(CHROME), "--headless", "--no-sandbox", "--disable-gpu", "--dump-dom", page.as_uri()],
                         capture_output=True, text=True).stdout
    gaps = json.loads(re.search(r'data-gaps="([^"]*)"', dom).group(1).replace("&quot;", '"'))
    assert len(gaps) == 2 and min(gaps) >= 0.9, gaps
    assert max(gaps) - min(gaps) < 0.05, gaps   # the same under black and gray headings


@needs_chrome
def test_stat_lines_fit_one_line_at_full_width_in_three_columns(tmp_path):
    """Every stat line gets the whole block width and fits on one line, even in the narrow layout."""
    import json
    import re
    import subprocess

    from aoscs.model import ArmyUnit, Sheet, UnitEntry, Warscroll

    from aoscs.render import render_html

    def unit(name, kind="unit", **kw):
        base = dict(id=name, name=name, kind=kind, move='12"', health="14", save="3+", control="5", ward=None,
                    banishment=None, keywords=[], weapons=[], abilities=[], models_min=3, cost=None)
        base.update(kw)
        return ArmyUnit(UnitEntry(name, 400, "R", reinforced=True), Warscroll(**base))

    scrolls = [unit(n) for n in ("Lorem Hunters with Ipsumscythes", "Lorem, First Thorn of Ipsum",
                                 "Lorem Hunters with Ipsumswords", "Dolor Sit Amet Consectetur Adipiscing")]
    scrolls.append(unit("Lorem Hive", kind="manifestation", move='8"', health="8", save="4+", control=None,
                        banishment="7+", ward="6+"))   # the widest stat line
    sheet = Sheet(header={"name": "Stats"}, sections=[], warscrolls=scrolls, tactic_cards=[], notes=None, footer="")
    probe = """<script>
    const out = [...document.querySelectorAll('.warscroll')].map(w => {
      const s = w.querySelector('.stats');
      return [new Set([...s.children].map(c => Math.round(c.getBoundingClientRect().top))).size,
              Math.round(s.getBoundingClientRect().width)];
    });
    document.body.setAttribute('data-s', JSON.stringify(out));
    </script>"""
    page = tmp_path / "stats.html"
    page.write_text(render_html(sheet, 3, 7.0).replace(_csp_meta(), "").replace("</body>", probe + "</body>"))   # 7pt: largest 3-column size
    dom = subprocess.run([str(CHROME), "--headless", "--no-sandbox", "--disable-gpu", "--window-size=816,1056",
                          "--dump-dom", page.as_uri()], capture_output=True, text=True).stdout
    rows = json.loads(re.search(r'data-s="([^"]*)"', dom).group(1).replace("&quot;", '"'))
    assert all(n == 1 for n, _ in rows), rows                      # one line each
    assert len({w for _, w in rows}) == 1, rows                    # nothing squeezes a stat line


@needs_chrome
def test_weapon_table_headers_share_one_size(tmp_path):
    import json
    import re
    import subprocess

    from aoscs.model import ArmyUnit, Sheet, UnitEntry, Warscroll, Weapon
    from aoscs.render import render_html

    w = Weapon("Lorem Blade", "melee", "", "3", "3+", "3+", "1", "2", "Crit (Mortal)")
    ws = Warscroll(id="x", name="Lorem", kind="unit", move='5"', health="5", save="4+", control="2", ward=None,
                   banishment=None, keywords=[], weapons=[w], abilities=[], models_min=1, cost=None)
    sheet = Sheet(header={"name": "T"}, sections=[], warscrolls=[ArmyUnit(UnitEntry("Lorem", 100, "R"), ws)],
                  tactic_cards=[], notes=None, footer="")
    probe = """<script>
    document.body.setAttribute('data-f', JSON.stringify([...document.querySelectorAll('table.weapons th')]
      .map(t => getComputedStyle(t).fontSize)));
    </script>"""
    page = tmp_path / "th.html"
    page.write_text(render_html(sheet, 2, 7).replace(_csp_meta(), "").replace("</body>", probe + "</body>"))
    dom = subprocess.run([str(CHROME), "--headless", "--no-sandbox", "--disable-gpu", "--dump-dom", page.as_uri()],
                         capture_output=True, text=True).stdout
    sizes = json.loads(re.search(r'data-f="([^"]*)"', dom).group(1).replace("&quot;", '"'))
    assert len(sizes) == 8 and len(set(sizes)) == 1, sizes


def test_chrome_flags_block_scripts_and_network(monkeypatch, tmp_path):
    import aoscs.fit as f
    seen = []
    monkeypatch.setattr(f, "_run_group", lambda cmd, timeout: seen.append(cmd))
    f.print_pdf(tmp_path / "a.html", tmp_path / "a.pdf", tmp_path / "chrome")
    for flag in ("--host-resolver-rules=MAP * ~NOTFOUND", "--proxy-server=127.0.0.1:9"):
        assert flag in f.CHROME_FLAGS
    assert all(flag in seen[0] for flag in f.CHROME_FLAGS)


def test_chromium_gets_no_secrets_and_its_group_is_killed(monkeypatch, tmp_path):
    import subprocess
    import aoscs.fit as f
    monkeypatch.setenv("NTFY_TOKEN", "tk_secret")
    monkeypatch.setenv("ACCESS_AUD", "aud")
    seen = {}

    class Proc:
        pid, returncode = 1, 0

        def communicate(self, timeout=None):
            return b"", b""

    def popen(cmd, **kw):
        seen.update(kw, cmd=cmd)
        return Proc()
    monkeypatch.setattr(f.subprocess, "Popen", popen)
    f.print_pdf(tmp_path / "a.html", tmp_path / "a.pdf", tmp_path / "chrome")
    assert "NTFY_TOKEN" not in seen["env"] and "ACCESS_AUD" not in seen["env"] and "PATH" in seen["env"]
    assert seen["start_new_session"] is True
    assert "--proxy-bypass-list=<-loopback>" in seen["cmd"]


def test_chromium_timeout_kills_the_whole_group(monkeypatch, tmp_path):
    import subprocess
    import aoscs.fit as f
    killed = []

    class Proc:
        pid = 4242

        def communicate(self, timeout=None):
            if not killed:
                raise subprocess.TimeoutExpired("chrome", timeout)
            return b"", b""

        def poll(self):
            return None

        def wait(self, timeout=None):
            return -9

    monkeypatch.setattr(f.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(f.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(subprocess.TimeoutExpired):
        f._run_group(["chrome"], timeout=1)
    assert killed and killed[0][0] == 4242


def test_pdfinfo_has_a_timeout(monkeypatch, tmp_path):
    import aoscs.fit as f
    seen = {}

    class R:
        stdout = "Pages:          2\n"

    def run(cmd, **kw):
        seen.update(kw)
        return R()
    monkeypatch.setattr(f.subprocess, "run", run)
    assert f.page_count(tmp_path / "x.pdf") == 2 and seen.get("timeout")


def test_ctrl_c_also_kills_the_whole_group(monkeypatch):
    import aoscs.fit as f
    killed = []

    class Proc:
        pid = 4343

        def communicate(self, timeout=None):
            if not killed:
                raise KeyboardInterrupt
            return b"", b""

    monkeypatch.setattr(f.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(f.os, "killpg", lambda pid, sig: killed.append(pid))
    with pytest.raises(KeyboardInterrupt):
        f._run_group(["chrome"], timeout=1)
    assert killed == [4343]
