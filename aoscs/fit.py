"""Print HTML to PDF with headless Chromium, shrinking until it fits one sheet (2 pages)."""
from __future__ import annotations

import os
import re
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MAX_PAGES = 2
FLOOR = 6.0


class ToolMissing(RuntimeError):
    """A required external program (Chromium) isn't available."""


@dataclass
class FitResult:
    pdf: Path
    html: Path
    columns: int
    font_pt: float
    pages: int
    overflow: bool


def candidates(columns: int | None) -> list[tuple[int, float]]:
    out = []
    for cols, start in ((2, 7.5), (3, 7.0)):
        if columns and cols != columns:
            continue
        f = start
        while f >= FLOOR - 1e-9:
            out.append((cols, round(f, 2)))
            f -= 0.25
    return out


def find_chrome() -> Path:
    env = os.environ.get("CHROME_BIN")
    if env:
        p = Path(env)
        if p.exists():
            return p
        raise ToolMissing(f"CHROME_BIN={env} does not exist; set CHROME_BIN to a headless Chromium")
    root = Path.home() / ".cache" / "ms-playwright"
    shells = sorted(root.glob("chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"),
                    key=lambda p: int(re.search(r"-(\d+)/", str(p)).group(1)))
    if shells:
        return shells[-1]
    raise ToolMissing("no headless Chromium found; set CHROME_BIN")


# The page is ours, but text in it can come from a pasted list: no way to reach any host. (Scripts are
# blocked by the page's own Content-Security-Policy; turning them off here stops headless printing.)
CHROME_FLAGS = ["--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-pdf-header-footer",
                "--disable-extensions", "--no-first-run",
                "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND",
                "--proxy-server=127.0.0.1:9", "--proxy-bypass-list=<-loopback>"]
# Only what Chromium and poppler need; never pass on secrets such as an ntfy token.
CHILD_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "TMPDIR", "FONTCONFIG_PATH", "XDG_CACHE_HOME",
             "XDG_CONFIG_HOME")


def _child_env() -> dict[str, str]:
    return {k: v for k in CHILD_ENV if (v := os.environ.get(k))}


def _run_group(cmd: list[str], timeout: float) -> str:
    """Run cmd in its own process group with a clean environment; on timeout kill the whole group, so no
    Chromium helper processes are left behind."""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                         env=_child_env())
    try:
        out, err = p.communicate(timeout=timeout)
    except BaseException:   # a timeout, or Ctrl-C: the new session means the terminal's signal never reaches it
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.communicate()
        raise
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, cmd, out, err)
    return out.decode("utf-8", "replace")


def print_pdf(html_path: Path, pdf_path: Path, chrome: Path) -> None:
    _run_group([str(chrome), *CHROME_FLAGS, f"--print-to-pdf={pdf_path}", Path(html_path).resolve().as_uri()],
               timeout=120)


def page_count(pdf: Path) -> int:
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, check=True, timeout=30,
                         env=_child_env()).stdout
    return int(re.search(r"^Pages:\s+(\d+)", out, re.M).group(1))


def fit(render: Callable[[int, float], str], out_stem: Path, columns: int | None = None,
        chrome: Path | None = None) -> FitResult:
    chrome = chrome or find_chrome()
    out_stem = Path(out_stem)
    out_stem.parent.mkdir(parents=True, exist_ok=True)
    html_path, pdf_path = out_stem.with_suffix(".html"), out_stem.with_suffix(".pdf")
    result = None
    for cols, font in candidates(columns):
        html_path.write_text(render(cols, font))
        print_pdf(html_path, pdf_path, chrome)
        pages = page_count(pdf_path)
        result = FitResult(pdf_path, html_path, cols, font, pages, pages > MAX_PAGES)
        if not result.overflow:
            return result
    return result
