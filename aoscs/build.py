"""The build steps, shared by the command line and the web page: list text in, a result out."""
from __future__ import annotations

import os
import re
import tomllib
import warnings
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from aoscs import fit as fit_module
from aoscs import source_aosdata
from aoscs.core_rules import core_overrides, load_core_rules
from aoscs.export_parse import parse_export
from aoscs.fit import FitResult
from aoscs.gwpdf import gw_names, latest_profiles, load_sources, match_profiles, points_warnings, source_text
from aoscs.layout import Options, build_sheet
from aoscs.model import ListSpec
from aoscs.overrides import apply, load_overrides, validate
from aoscs.render import render_html
from aoscs.resolve import ResolveError, Unresolved, load_aliases, normalize, resolve
from aoscs.source_aosdata import CatalogError, DataUnavailable, load_catalog

ROOT = Path(__file__).resolve().parent.parent
LEAVE_OFF_KINDS = {"unit", "enhancement", "terrain"}   # a formation or lore would drop too much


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


def _all_overrides():
    local = _local()
    return load_overrides(local / "overrides.toml") + core_overrides(local / "core-rules.md")


def _validate() -> list[str]:
    return validate(_all_overrides(), lambda sid: source_text(sid, _cache()))


def known_factions(data_dir: Path) -> dict[str, set[str]]:
    """Faction names and their Army of Renown names, from the data's catalog file names. Only a name with
    its own "<Faction>.cat" counts: one with just a Library (Orruk Warclans, since it was split) can't be built."""
    known: dict[str, set[str]] = {}
    cats = list(Path(data_dir).glob("*.cat"))
    playable = {p.stem for p in cats if " - " not in p.stem}
    for cat_file in cats:
        faction, _, rest = cat_file.stem.partition(" - ")
        if faction in ("Lores", "Regiments of Renown") or faction not in playable:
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


@dataclass
class BuildOptions:
    out_dir: Path
    core: bool = True
    tactics: bool = True
    warscrolls: bool = True
    notes: str | None = None
    columns: int | None = None
    ref: str | None = None                  # None: config.toml's ref, else "main"
    refresh: bool = False
    picks: dict[str, str] = field(default_factory=dict)              # name as listed -> data name, this build only
    leave_off: list[tuple[str, str]] = field(default_factory=list)   # (kind, name as listed)


@dataclass
class BuildResult:
    status: str                  # "ok" | "unmatched" | "no_faction" | "overrides" | "no_data"
    notices: list[str] = field(default_factory=list)     # shown on every path, before anything else
    warnings: list[str] = field(default_factory=list)    # shown after a successful build
    errors: list[str] = field(default_factory=list)
    unmatched: list[Unresolved] = field(default_factory=list)
    fitted: FitResult | None = None
    name: str = ""
    faction: str = ""
    largest: list[tuple[str, int]] = field(default_factory=list)
    fell_back: str | None = None   # the fetch warning, when aos-data fell back to the cache
    override_notes: list[str] = field(default_factory=list)  # also in warnings; for whoever maintains overrides
    ref: str = ""


def _leave_off(spec: ListSpec, leave_off: list[tuple[str, str]]) -> list[str]:
    """Drop what the person chose to leave off this sheet, and return the names that were in the list.
    Names not in the list are ignored."""
    before = ([u.name for u in spec.units] + [m for r in spec.ror for m in r.members]
              + [e[0] for u in spec.units for e in u.enhancements] + list(spec.faction_terrain))
    drop = {kind: set() for kind in LEAVE_OFF_KINDS}
    for kind, name in leave_off:
        if kind in drop:
            drop[kind].add(normalize(name))
    if drop["unit"]:
        spec.units = [u for u in spec.units if normalize(u.name) not in drop["unit"]]
        for r in spec.ror:
            r.members = [m for m in r.members if normalize(m) not in drop["unit"]]
    if drop["enhancement"]:
        for u in spec.units:
            u.enhancements = [e for e in u.enhancements if normalize(e[0]) not in drop["enhancement"]]
    if drop["terrain"]:
        spec.faction_terrain = [t for t in spec.faction_terrain if normalize(t) not in drop["terrain"]]
    after = ([u.name for u in spec.units] + [m for r in spec.ror for m in r.members]
             + [e[0] for u in spec.units for e in u.enhancements] + list(spec.faction_terrain))
    gone = list(before)
    for name in after:
        gone.remove(name)
    return list(dict.fromkeys(gone))


def run(text: str, opts: BuildOptions, *, fetch=source_aosdata.fetch, fit=fit_module.fit) -> BuildResult:
    cfg = _config()
    ref = opts.ref or cfg.get("ref", "main")
    try:
        with warnings.catch_warnings(record=True) as caught:   # e.g. "using cache": show it like any warning
            warnings.simplefilter("always")
            data = fetch(ref, _cache(), refresh=opts.refresh)
    except DataUnavailable as e:
        return BuildResult("no_data", errors=[str(e)], ref=ref)
    notices = [str(w.message) for w in caught]
    fell_back = next((n for n in notices if "using cache" in n), None)
    spec = parse_export(text, known_factions(data))
    notices += [f"unrecognized export line: {line}" for line in spec.unparsed]
    result = BuildResult("ok", notices=notices, fell_back=fell_back, ref=ref, name=spec.name, faction=spec.faction)
    try:
        cat = load_catalog(data, spec.faction, spec.army_of_renown, spec.ghb)
    except CatalogError as e:
        result.status, result.errors = "no_faction", [str(e)]
        return result
    result.notices += [f"left off this sheet: {name}" for name in _leave_off(spec, opts.leave_off)]
    aliases = {**load_aliases(ROOT / "aliases.toml"), **load_aliases(_local() / "aliases.toml"),
               **{normalize(k): v for k, v in opts.picks.items()}}
    sources = load_sources(_local() / "sources.toml")
    prof = latest_profiles(sources, _cache(), spec.faction) if sources else None
    matches = match_profiles(spec, prof[1], cat.units, aliases) if prof else []
    if prof:
        gw_names(spec, matches)
    overrides = load_overrides(_local() / "overrides.toml")
    try:
        army = resolve(spec, cat, aliases, overrides)
    except ResolveError as e:
        result.status, result.unmatched = "unmatched", e.unresolved
        return result
    errors = _validate()
    if errors:
        result.status, result.errors = "overrides", errors
        return result
    army, override_notes = apply(army, overrides)
    result.override_notes = override_notes
    warns = army.warnings + override_notes
    if prof:
        warns += points_warnings(spec, prof[1], matches)
    core = load_core_rules(_local() / "core-rules.md")
    if not core and opts.core:
        warns.append(f"no {_local() / 'core-rules.md'}, so core rules are left off")
    sheet = build_sheet(army, core, Options(core=opts.core, tactics=opts.tactics, warscrolls=opts.warscrolls,
                                            notes=opts.notes), _footer(cat, sources))
    warns += sheet.warnings
    result.warnings = warns
    result.fitted = fit(lambda c, f: render_html(sheet, c, f), Path(opts.out_dir) / _slug(spec.name),
                        columns=opts.columns)
    if result.fitted.overflow:
        result.largest = _section_sizes(sheet)
    return result
