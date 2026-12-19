"""Command line: build a sheet, ingest a GW PDF, and check overrides."""
from __future__ import annotations

import argparse
from collections import Counter
import subprocess
import urllib.error
import warnings
import json
import os
import re
import sys
import tomllib
from datetime import date
from pathlib import Path

from aoscs.core_rules import core_overrides, load_core_rules
from aoscs.export_parse import parse_export
from aoscs.fit import ToolMissing, fit
from aoscs.gwpdf import (TYPES, current_profiles, gw_names, ingest, latest_profiles, load_sources, match_profiles,
                         pdf_dir, points_warnings, source_text)
from aoscs.layout import Options, build_sheet
from aoscs.overrides import apply, load_overrides, validate
from aoscs.render import render_html
from aoscs.resolve import ResolveError, load_aliases, resolve
from aoscs.source_aosdata import CatalogError, DataUnavailable, fetch, load_catalog

ROOT = Path(__file__).resolve().parent.parent

# Exit codes (2 is left to argparse for usage errors; 1 means an unexpected bug)
EXIT_OVERRIDES = 3
EXIT_DOWNLOAD = 4
EXIT_CATALOG = 5
EXIT_UNMATCHED = 6
EXIT_TOOL = 7
TOOLS = {"pdftotext", "pdfinfo"}


def _local() -> Path:
    return Path(os.environ.get("AOSCS_LOCAL", ROOT / "local"))


def _cache() -> Path:
    return Path(os.environ.get("AOSCS_CACHE", Path.home() / ".cache" / "aos-cheatsheet"))


def _config() -> dict:
    p = _local() / "config.toml"
    return tomllib.loads(p.read_text()) if p.exists() else {}


def _slug(s: str, limit: int = 60) -> str:
    """File name for the sheet; long list names are cut at a word break."""
    slug = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "sheet"
    if len(slug) > limit:
        cut = slug[:limit]
        slug = cut[:cut.rfind("-")] if "-" in cut[limit // 2:] else cut
    return slug.strip("-")


def _windows_path(p: Path) -> str | None:
    """The path Windows sees when running under WSL, for printing from Windows."""
    distro = os.environ.get("WSL_DISTRO_NAME")
    if not distro:
        return None
    return "\\\\wsl$\\" + distro + str(Path(p).resolve()).replace("/", "\\")


def _all_overrides():
    local = _local()
    return load_overrides(local / "overrides.toml") + core_overrides(local / "core-rules.md")


def _validate() -> list[str]:
    return validate(_all_overrides(), lambda sid: source_text(sid, _cache()))


def known_factions(data_dir: Path) -> dict[str, set[str]]:
    """Faction names and their Army of Renown names, from the data's catalog file names."""
    known: dict[str, set[str]] = {}
    for cat_file in Path(data_dir).glob("*.cat"):
        faction, _, rest = cat_file.stem.partition(" - ")
        if faction in ("Lores", "Regiments of Renown"):
            continue
        known.setdefault(faction, set())
        if rest and rest != "Library" and "[LEGENDS" not in rest:
            known[faction].add(rest)
    return known


def _footer(cat, sources) -> str:
    parts = [f"aos-data {cat.ref} @{(cat.sha or '?')[:7]} ({cat.date or '?'})"]
    if sources:
        parts.append(f"{len(sources)} GW PDF{'s' if len(sources) != 1 else ''}")
    parts.append(f"generated {date.today().isoformat()}")
    return " · ".join(parts)


def _section_sizes(sheet) -> list[tuple[str, int]]:
    sizes = []
    for s in sheet.sections:
        n = sum(len(e.ability.effect) + len(e.ability.declare) + len(e.label) for b in s.blocks for e in b.entries)
        sizes.append((s.title, n))
    if sheet.tactic_cards:
        sizes.append(("Battle Tactics (--no-tactics)", sum(len(c.card) + sum(len(t[1]) for t in c.tiers) for c in sheet.tactic_cards)))
    if sheet.warscrolls:
        sizes.append(("Warscrolls (--no-warscrolls)", 400 * len(sheet.warscrolls)))
    return sorted(sizes, key=lambda x: -x[1])


def cmd_build(a) -> int:
    cfg = _config()
    ref = a.ref or cfg.get("ref", "main")
    try:
        with warnings.catch_warnings(record=True) as caught:   # e.g. "using cache": show it like any warning
            warnings.simplefilter("always")
            data = fetch(ref, _cache(), refresh=a.refresh)
    except DataUnavailable as e:
        print(f"error: {e}")
        return EXIT_DOWNLOAD
    for w in caught:
        print(f"warning: {w.message}")
    spec = parse_export(Path(a.list).read_text(), known_factions(data))
    for line in spec.unparsed:  # shown on every exit path: it often explains a resolve failure
        print(f"warning: unrecognized export line: {line}")
    try:
        cat = load_catalog(data, spec.faction, spec.army_of_renown)
    except CatalogError as e:
        print(f"error: {e}")
        return EXIT_CATALOG
    aliases = {**load_aliases(ROOT / "aliases.toml"), **load_aliases(_local() / "aliases.toml")}
    sources = load_sources(_local() / "sources.toml")
    prof = latest_profiles(sources, _cache(), spec.faction) if sources else None
    matches = match_profiles(spec, prof[1], cat.units, aliases) if prof else []
    if prof:
        gw_names(spec, matches)
    try:
        army = resolve(spec, cat, aliases)
    except ResolveError as e:
        print(json.dumps([{"kind": u.kind, "name": u.name, "candidates": u.candidates} for u in e.unresolved],
                         indent=1))
        return EXIT_UNMATCHED
    errors = _validate()
    if errors:
        print("override validation failed:")
        for err in errors:
            print("  " + err)
        return EXIT_OVERRIDES
    army, warns = apply(army, load_overrides(_local() / "overrides.toml"))
    warns = army.warnings + warns
    if prof:
        warns += points_warnings(spec, prof[1], matches)
    use_core = cfg.get("core", True) and not a.no_core
    use_tactics = cfg.get("tactics", True) and not a.no_tactics
    use_warscrolls = cfg.get("warscrolls", True) and not a.no_warscrolls
    core = load_core_rules(_local() / "core-rules.md")
    if not core and use_core:
        warns.append(f"no {_local() / 'core-rules.md'}, so core rules are left off")
    notes = Path(a.notes).read_text() if a.notes else None
    opts = Options(core=use_core, tactics=use_tactics, warscrolls=use_warscrolls, notes=notes)
    sheet = build_sheet(army, core, opts, _footer(cat, sources))
    warns += sheet.warnings
    out_dir = Path(a.out or os.environ.get("AOSCS_OUT") or cfg.get("out") or ROOT / "out")
    result = fit(lambda c, f: render_html(sheet, c, f), out_dir / _slug(spec.name), columns=a.columns)
    for w in warns:
        print(f"warning: {w}")
    print(f"{result.columns} columns at {result.font_pt:g}pt, pages: {result.pages}")
    if result.overflow:
        print(f"OVERFLOW: {result.pages} pages even at {result.font_pt:g}pt / {result.columns} columns. Largest sections:")
        for title, n in _section_sizes(sheet)[:6]:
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
