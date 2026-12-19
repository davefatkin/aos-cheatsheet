"""Command line: build a sheet, ingest a GW PDF, and check overrides."""
from __future__ import annotations

import argparse
from collections import Counter
import subprocess
import urllib.error
import json
import os
import re
import sys
from pathlib import Path

from aoscs import build
from aoscs.build import (ROOT, _all_overrides, _cache, _config, _footer, _local, _section_sizes, _slug,  # noqa: F401
                         _validate, known_factions)
from aoscs.core_rules import core_overrides
from aoscs.fit import ToolMissing, fit
from aoscs.gwpdf import TYPES, current_profiles, ingest, load_sources, pdf_dir
from aoscs.overrides import load_overrides
from aoscs.source_aosdata import DataUnavailable, fetch  # noqa: F401 (DataUnavailable: tests raise cli.DataUnavailable)

# Exit codes (2 is left to argparse for usage errors; 1 means an unexpected bug)
EXIT_OVERRIDES = 3
EXIT_DOWNLOAD = 4
EXIT_CATALOG = 5
EXIT_UNMATCHED = 6
EXIT_TOOL = 7
TOOLS = {"pdftotext", "pdfinfo"}


def _windows_path(p: Path) -> str | None:
    """The path Windows sees when running under WSL, for printing from Windows."""
    distro = os.environ.get("WSL_DISTRO_NAME")
    if not distro:
        return None
    return "\\\\wsl$\\" + distro + str(Path(p).resolve()).replace("/", "\\")


def cmd_build(a) -> int:
    cfg = _config()
    opts = build.BuildOptions(
        out_dir=Path(a.out or os.environ.get("AOSCS_OUT") or cfg.get("out") or ROOT / "out"),
        core=cfg.get("core", True) and not a.no_core,
        tactics=cfg.get("tactics", True) and not a.no_tactics,
        warscrolls=cfg.get("warscrolls", True) and not a.no_warscrolls,
        notes=Path(a.notes).read_text() if a.notes else None,
        columns=a.columns, ref=a.ref, refresh=a.refresh)
    r = build.run(Path(a.list).read_text(), opts, fetch=fetch, fit=fit)
    if r.status == "no_data":
        print(f"error: {r.errors[0]}")
        return EXIT_DOWNLOAD
    for n in r.notices:   # shown on every exit path: an unrecognized line often explains a resolve failure
        print(f"warning: {n}")
    if r.status == "no_faction":
        print(f"error: {r.errors[0]}")
        return EXIT_CATALOG
    if r.status == "unmatched":
        print(json.dumps([{"kind": u.kind, "name": u.name, "candidates": u.candidates} for u in r.unmatched],
                         indent=1))
        return EXIT_UNMATCHED
    if r.status == "overrides":
        print("override validation failed:")
        for err in r.errors:
            print("  " + err)
        return EXIT_OVERRIDES
    result = r.fitted
    for w in r.warnings:
        print(f"warning: {w}")
    print(f"{result.columns} columns at {result.font_pt:g}pt, pages: {result.pages}")
    if result.overflow:
        print(f"OVERFLOW: {result.pages} pages even at {result.font_pt:g}pt / {result.columns} columns. Largest sections:")
        for title, n in r.largest[:6]:
            print(f"  {title}: ~{n} chars")
    print(f"PDF:  {result.pdf}")
    if win := _windows_path(result.pdf):
        print(f"      {win}")
    return 0


def read_pdf_list(path: Path) -> tuple[list[tuple[str, str, str | None]], list[str]]:
    """Lines of "TYPE URL [FACTION]"; blank lines and # comments are skipped."""
    jobs, errors = [], []
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2 or parts[0] not in TYPES:
            errors.append(f"{path} line {n}: expected TYPE URL [FACTION] with TYPE one of {', '.join(TYPES)}")
            continue
        jobs.append((parts[0], parts[1], " ".join(parts[2:]) or None))
    return jobs, errors


def cmd_ingest(a) -> int:
    if a.from_file:
        jobs, errors = read_pdf_list(Path(a.from_file))
        if errors:
            for err in errors:
                print(f"error: {err}")
            return 2
    else:
        jobs = [(a.type, a.url, a.faction)]
    cfg = _config()
    known = None
    try:
        data = fetch(cfg.get("ref", "main"), _cache())
        known = sorted(known_factions(data))
    except DataUnavailable:
        pass
    failed = 0
    for type_, url, faction in jobs:
        try:
            src = ingest(url, type_, faction, _cache(), _local() / "sources.toml", known_factions=known)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if isinstance(e, FileNotFoundError) and e.filename in TOOLS:
                raise
            print(f"error: could not download {url} ({e})")
            failed += 1
            continue
        d = pdf_dir(_cache())
        print(f"source id: {src.id}  ({src.title})")
        print(f"text:   {d / (src.id + '.txt')}")
        if faction:
            print(f"section: {d / (src.id + '.' + _slug(faction) + '.txt')}")
    return EXIT_DOWNLOAD if failed else 0


def cmd_sources(_a) -> int:
    sources = load_sources(_local() / "sources.toml")
    if not sources:
        print("no PDFs ingested yet")
        return 0
    overrides = Counter(o.source for o in load_overrides(_local() / "overrides.toml"))
    core = Counter(o.source for o in core_overrides(_local() / "core-rules.md"))
    current = current_profiles(sources)
    for s in sources:
        notes = []
        if n := overrides.get(s.id, 0):
            notes.append(f"{n} override{'s' if n != 1 else ''}")
        if n := core.get(s.id, 0):
            notes.append(f"{n} core rule{'s' if n != 1 else ''}")
        if s.type == "profiles":
            notes.append("used by the points check" if s.id == current.id else f"replaced by {current.id}")
        title = s.title if s.title != s.id else re.sub(r"\.pdf$", "", s.url.rsplit("/", 1)[-1])
        print(f"{s.id}  {s.type:9} {s.fetched}  {(s.faction or '-')[:22]:22}  {title[:48]}"
              + (f"  ({', '.join(notes)})" if notes else ""))
    return 0


def cmd_check(_a) -> int:
    errors = _validate()
    for err in errors:
        print(err)
    if not errors:
        print("overrides OK")
    return EXIT_OVERRIDES if errors else 0


def cmd_serve(a) -> int:
    from aoscs import web
    from aoscs.access import AccessVerifier
    try:
        verifier = AccessVerifier.from_env()
        web.Notifier.from_env()   # a bad NTFY_URL should stop start-up, not the first alert
    except ValueError as e:
        print(f"error: {e}")
        return 2
    if verifier is None and not a.no_access_check:
        print("error: set ACCESS_TEAM_DOMAIN and ACCESS_AUD (your Cloudflare Access team domain and the "
              "application's AUD tag), or start with --no-access-check")
        return 2
    if verifier is None:
        print("warning: --no-access-check: anyone who can reach this port can use the sheet maker")
    web.serve(a.host, a.port, verifier)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aoscs", description="AoS list cheat sheet generator")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build a cheat sheet PDF from a list export")
    b.add_argument("list")
    b.add_argument("--notes")
    b.add_argument("--no-core", action="store_true")
    b.add_argument("--no-tactics", action="store_true")
    b.add_argument("--no-warscrolls", action="store_true",
                   help="leave out warscroll blocks (unit passive abilities are only listed there)")
    b.add_argument("--columns", type=int, choices=(2, 3))
    b.add_argument("--ref")
    b.add_argument("--out")
    b.add_argument("--refresh", action="store_true")
    b.set_defaults(func=cmd_build)
    i = sub.add_parser("ingest", help="download and extract a GW update PDF")
    i.add_argument("url", nargs="?")
    i.add_argument("--type", choices=TYPES)
    i.add_argument("--faction")
    i.add_argument("--from", dest="from_file", metavar="FILE",
                   help='ingest every PDF listed in FILE, one "TYPE URL [FACTION]" per line')
    i.set_defaults(func=cmd_ingest)
    sr = sub.add_parser("sources", help="list ingested PDFs, their ids, and which overrides use them")
    sr.set_defaults(func=cmd_sources)
    c = sub.add_parser("check-overrides", help="verify overrides word for word against their PDFs")
    c.set_defaults(func=cmd_check)
    sv = sub.add_parser("serve", help="run the web page for making sheets")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8080)
    sv.add_argument("--no-access-check", action="store_true",
                    help="don't require a Cloudflare Access token (only where you trust everyone who can connect)")
    sv.set_defaults(func=cmd_serve)
    args = p.parse_args(argv)
    if args.cmd == "ingest" and not args.from_file and not (args.url and args.type):
        p.error("ingest needs a URL and --type, or --from FILE")
    try:
        return args.func(args)
    except ToolMissing as e:
        print(f"error: {e}")
    except FileNotFoundError as e:
        if e.filename not in TOOLS:
            raise
        print(f"error: {e.filename} not found; install poppler-utils (pdftotext, pdfinfo)")
    except subprocess.CalledProcessError as e:
        cmd = e.cmd[0] if isinstance(e.cmd, (list, tuple)) else e.cmd
        print(f"error: {Path(str(cmd)).name} failed (exit {e.returncode})")
    return EXIT_TOOL


if __name__ == "__main__":
    sys.exit(main())
