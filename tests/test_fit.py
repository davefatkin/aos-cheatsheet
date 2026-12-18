import shutil

import pytest

from aoscs.fit import candidates, find_chrome, fit, page_count

try:
    CHROME = find_chrome()
except RuntimeError:
    CHROME = None
needs_chrome = pytest.mark.skipif(CHROME is None or shutil.which("pdfinfo") is None, reason="no chromium/pdfinfo")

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
