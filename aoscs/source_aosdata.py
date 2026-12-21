"""Fetch opengameproject/aos-data and parse its BattleScribe XML into a Catalog."""
from __future__ import annotations

import io
import json
import re
import tarfile
import time
import urllib.request
import warnings
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

from aoscs.model import Ability, Catalog, TacticCard, Warscroll, Weapon
from aoscs.overrides import canon, same_text
from aoscs.timing import parse_timing

REPO = "opengameproject/aos-data"
TIMEOUT = 30  # seconds per network operation; a silently dropped connection shouldn't hang a build
TARBALL = "https://codeload.github.com/" + REPO + "/tar.gz/{ref}"
COMMIT_API = "https://api.github.com/repos/" + REPO + "/commits/{ref}"

ENHANCEMENT_EXCLUDE = {"Battle Wounds + Scars", "Paths"}
LINK_EXCLUDE = ENHANCEMENT_EXCLUDE | {"General", "Renown"}
LORE_GROUPS = {"Spell Lores", "Prayer Lores", "Manifestation Lores"}
TIERS = ("Affray", "Strike", "Domination")


class DataUnavailable(Exception):
    pass


class CatalogError(Exception):
    pass


# --- fetch -------------------------------------------------------------------

def _read(opener, url: str) -> bytes:
    with opener(url, timeout=TIMEOUT) as r:
        return r.read()


def fetch(ref: str, cache_root: Path, max_age_days: int = 7, refresh: bool = False,
          opener=urllib.request.urlopen) -> Path:
    """Return a directory with the ref's top-level .cat/.gst files, downloading if stale."""
    dest = Path(cache_root) / "aos-data" / ref.replace("/", "_")
    meta_path = dest / "meta.json"
    if meta_path.exists() and not refresh:
        meta = json.loads(meta_path.read_text())
        fetched = datetime.fromisoformat(meta.get("fetched", "2000-01-01")).date()
        if (date.today() - fetched).days <= max_age_days:
            return dest
    try:
        blob = _read(opener, TARBALL.format(ref=ref))
        sha = cdate = None
        try:
            info = json.loads(_read(opener, COMMIT_API.format(ref=ref)))
            sha = info.get("sha")
            cdate = (info.get("commit", {}).get("committer", {}).get("date") or "")[:10] or None
        except Exception as e:  # metadata is nice-to-have
            warnings.warn(f"could not read aos-data commit info for '{ref}': {e}")
    except Exception as e:
        if meta_path.exists():
            warnings.warn(f"aos-data ref '{ref}' could not be downloaded ({e}); using cache")
            return dest
        raise DataUnavailable(
            f"aos-data ref '{ref}' could not be downloaded ({e}) and there is no cache. "
            f"Check the ref name and network.") from e

    # unpack in memory first, so a download cut off halfway can't wipe a good cache
    files: dict[str, bytes] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            for m in tar.getmembers():
                parts = m.name.split("/")
                if m.isfile() and len(parts) == 2 and parts[1].endswith((".cat", ".gst")):
                    f = tar.extractfile(m)
                    if f:
                        files[parts[1]] = f.read()
    except (tarfile.TarError, EOFError, OSError) as e:
        if meta_path.exists():
            warnings.warn(f"aos-data ref '{ref}' download was incomplete ({e}); using cache")
            return dest
        raise DataUnavailable(f"aos-data ref '{ref}' download was incomplete ({e}) and there is no cache.") from e
    dest.mkdir(parents=True, exist_ok=True)
    for old in list(dest.glob("*.cat")) + list(dest.glob("*.gst")):
        old.unlink()
    for name, data in files.items():
        (dest / name).write_bytes(data)
    meta_path.write_text(json.dumps({"ref": ref, "sha": sha, "date": cdate,
                                     "fetched": date.today().isoformat()}))
    return dest


# --- parse -------------------------------------------------------------------

def _ns(tag: str) -> str:
    return tag.split("}")[-1]


def _kids(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _ns(c.tag) == name]


def _chars(profile: ET.Element) -> dict[str, str]:
    return {c.get("name"): (c.text or "").strip() for c in profile.iter() if _ns(c.tag) == "characteristic"}


def _ability(profile: ET.Element, label: str) -> Ability:
    ch = _chars(profile)
    passive = profile.get("typeName") == "Ability (Passive)"
    return Ability(
        name=profile.get("name", "").strip(),
        label=label,
        timing=parse_timing(None if passive else ch.get("Timing")),
        declare=ch.get("Declare", ""),
        effect=ch.get("Effect", ""),
        keywords=ch.get("Keywords", ""),
        casting_value=ch.get("Casting Value") or None,
        chanting_value=ch.get("Chanting Value") or None,
        command_cost=ch.get("Cost") or None,
        used_by=ch.get("Used By", ""),
    )


def _profiles(el: ET.Element, index: dict[str, ET.Element] | None = None, depth: int = 0) -> list[ET.Element]:
    """Profiles inside el, plus those of shared entries it links to."""
    out = [p for p in el.iter() if _ns(p.tag) == "profile"]
    if index is None or depth > 2:
        return out
    for link in el.iter():
        tag = _ns(link.tag)
        if tag not in ("entryLink", "infoLink") or (link.get("name") or "").strip() in LINK_EXCLUDE:
            continue
        target = index.get(link.get("targetId", ""))
        if target is None or target is el:
            continue
        if _ns(target.tag) == "profile":
            out.append(target)
        elif _ns(target.tag) in ("selectionEntry", "selectionEntryGroup") and target.get("type") != "unit":
            out.extend(_profiles(target, index, depth + 1))
    return out


def _abilities(el: ET.Element, label: str, index: dict[str, ET.Element] | None = None,
               core_ids: frozenset[str] = frozenset()) -> list[Ability]:
    """Ability profiles of el. Profiles whose id is in core_ids (the game system file's core keyword
    rules, such as Champion, Musician, and Fly) are marked as core."""
    out, seen = [], set()
    for p in _profiles(el, index):
        if (p.get("typeName") or "").startswith("Ability"):
            a = _ability(p, label)
            if p.get("id") in core_ids:
                a.origin = "core"  # shown only when core rules are on
            key = (a.name, canon(a.effect))
            if key not in seen:
                seen.add(key)
                out.append(a)
    return out


def _warscroll(entry: ET.Element, index: dict[str, ET.Element] | None = None,
               core_ids: frozenset[str] = frozenset()) -> Warscroll:
    name = entry.get("name", "").strip()
    cats = [c.get("name", "") for c in entry.iter() if _ns(c.tag) == "categoryLink"]
    upper = {c.upper() for c in cats}
    kind = "manifestation" if "MANIFESTATION" in upper else "terrain" if "FACTION TERRAIN" in upper else "unit"
    stats: dict[str, str] = {}
    weapons: list[Weapon] = []
    for p in _profiles(entry, index):
        t = p.get("typeName") or ""
        if t in ("Unit", "Manifestation") and not stats:
            stats = _chars(p)
        elif t in ("Melee Weapon", "Ranged Weapon"):
            ch = _chars(p)
            if any(w.name == p.get("name") and w.kind == ("melee" if t.startswith("Melee") else "ranged") for w in weapons):
                continue
            weapons.append(Weapon(
                name=p.get("name", "").strip(), kind="melee" if t.startswith("Melee") else "ranged",
                rng=ch.get("Rng", ""), atk=ch.get("Atk", ""), hit=ch.get("Hit", ""), wnd=ch.get("Wnd", ""),
                rnd=ch.get("Rnd", ""), dmg=ch.get("Dmg", ""), abilities=ch.get("Ability", "")))
    ward = None
    for c in cats:
        if m := re.match(r"^WARD \((\d\+)\)$", c.strip(), re.I):
            ward = m.group(1)
    models_min = None
    for m in entry.iter():  # sum the minimum of every model type (leader + rank and file)
        if _ns(m.tag) == "selectionEntry" and m.get("type") == "model":
            for c in m.iter():
                if _ns(c.tag) == "constraint" and c.get("type") == "min":
                    models_min = (models_min or 0) + int(float(c.get("value", "0")))
                    break
    return Warscroll(
        id=entry.get("id", ""), name=name, kind=kind,
        move=stats.get("Move", ""), health=stats.get("Health", ""), save=stats.get("Save", ""),
        control=stats.get("Control"), ward=ward, banishment=stats.get("Banishment"),
        keywords=cats, weapons=weapons, abilities=_abilities(entry, name, index, core_ids),
        options=sorted({e.get("name", "").strip() for e in entry.iter()
                        if _ns(e.tag) == "selectionEntry" and e.get("type") == "upgrade"}),
        models_min=models_min, cost=None)


def _card(profile: ET.Element) -> TacticCard:
    ch = _chars(profile)
    tiers = []
    for tier in TIERS:
        text = ch.get(tier, "")
        if not text:
            continue
        title, _, body = text.partition(":")
        tiers.append((f"{tier}: {title.strip()}", body.strip()))
    return TacticCard(name=profile.get("name", "").strip(), card=ch.get("Card", ""), tiers=tiers)


def _parse(path: Path) -> ET.Element:
    return ET.parse(path).getroot()


_HANDBOOK_YEARS = re.compile(r"\b\d{4}-\d{2}\b")


def _handbooks(roots) -> dict[str, str]:
    """The General's Handbooks the data knows, as id -> years ("2026-27")."""
    return {e.get("id"): m.group() for r in roots for e in r.iter()
            if _ns(e.tag) == "forceEntry" and "General's Handbook" in (e.get("name") or "")
            and (m := _HANDBOOK_YEARS.search(e.get("name")))}


def _out_of_season(el: ET.Element, handbooks: dict[str, str], years: str | None) -> bool:
    """Whether el is hidden, and shown only for handbooks other than this one. Last season's tables stay
    in the data that way. Something hidden for any other reason isn't this function's business."""
    if el.get("hidden") != "true":
        return False
    shown_for = {handbooks[c.get("childId")] for holder in _kids(el, "modifiers") + _kids(el, "modifierGroups")
                 for c in holder.iter() if _ns(c.tag) == "condition" and c.get("childId") in handbooks}
    return bool(shown_for) and years not in shown_for


def load_catalog(data_dir: Path, faction: str, army_of_renown: str | None = None,
                 handbook: str | None = None) -> Catalog:
    """Enhancements and formations come from the season of the handbook the list names, or from the newest
    one in the data when the list doesn't name one the data has."""
    data_dir = Path(data_dir)
    roots: dict[str, ET.Element] = {}
    for p in sorted(data_dir.glob("*.gst")) + sorted(data_dir.glob("*.cat")):
        roots[p.name] = _parse(p)
    faction_cat = roots.get(f"{faction}.cat")
    if faction_cat is None:
        raise CatalogError(f"no catalog for faction '{faction}' in {data_dir} "
                           "(is the export's second line the faction name?)")

    index: dict[str, ET.Element] = {}
    for r in roots.values():
        for e in r.iter():
            if e.get("id"):
                index.setdefault(e.get("id"), e)
    core_ids = frozenset(e.get("id") for fname, r in roots.items() if fname.endswith(".gst")
                         for e in r.iter() if e.get("id"))

    # every unit in every library/system file, for RoR and universal manifestations
    all_units: dict[str, list[Warscroll]] = {}
    for fname, r in roots.items():
        for e in r.iter():
            if _ns(e.tag) == "selectionEntry" and e.get("type") == "unit":
                ws = _warscroll(e, index, core_ids)
                all_units.setdefault(ws.name, []).append(ws)

    own_files = {f"{faction}.cat", f"{faction} - Library.cat"}
    if army_of_renown:
        aor = f"{faction} - {army_of_renown}.cat"
        if aor not in roots:
            raise CatalogError(f"no Army of Renown catalog file '{aor}'")
        own_files.add(aor)
    # the faction's units: defined in its own files, or linked from them (e.g. a shared named character)
    units: dict[str, Warscroll] = {}
    for f in sorted(own_files):
        if f not in roots:
            continue
        for e in roots[f].iter():
            target = e
            if _ns(e.tag) == "entryLink" and e.get("type") == "selectionEntry":
                target = index.get(e.get("targetId", ""))
            if target is not None and _ns(target.tag) == "selectionEntry" and target.get("type") == "unit":
                name = target.get("name", "").strip()
                if name not in units:
                    units[name] = _warscroll(target, index, core_ids)

    # enhancements / formations / lores from the faction catalog's groups
    enhancements: dict[str, tuple[str, list[Ability]]] = {}
    formations: dict[str, list[Ability]] = {}
    lores: dict[str, list[Ability]] = {}
    ambiguous: dict[str, list[list[Ability]]] = {}

    handbooks = _handbooks(r for fname, r in roots.items() if fname.endswith(".gst"))
    named = _HANDBOOK_YEARS.search(handbook or "")
    years = named.group() if named and named.group() in handbooks.values() else max(handbooks.values(), default=None)

    def in_season(el: ET.Element):
        """el and everything in it, without the parts that belong to another season."""
        if _out_of_season(el, handbooks, years):
            return
        yield el
        for child in el:
            yield from in_season(child)

    def entries_under(group: ET.Element, depth: int = 0):
        for e in in_season(group):
            if _ns(e.tag) == "selectionEntry":
                yield e
            elif _ns(e.tag) == "entryLink" and depth < 4:
                t = index.get(e.get("targetId", ""))
                if t is None:
                    continue
                if e.get("type") == "selectionEntry":
                    if not _out_of_season(t, handbooks, years):
                        yield t
                elif e.get("type") == "selectionEntryGroup":
                    yield from entries_under(t, depth + 1)

    def lore_abilities(group: ET.Element, lname: str) -> list[Ability]:
        abil: list[Ability] = []
        for sub in entries_under(group):
            if sub.get("type") == "unit":
                continue  # manifestation warscrolls linked from the lore
            abil.extend(a for a in _abilities(sub, lname)
                        if (a.casting_value or a.chanting_value) and a.name not in {x.name for x in abil})
        return abil

    faction_roots = [roots[f] for f in own_files if f in roots]
    for root in faction_roots:
        for holder in _kids(root, "sharedSelectionEntryGroups"):
            for group in _kids(holder, "selectionEntryGroup"):
                gname = group.get("name", "").strip()
                if gname in ENHANCEMENT_EXCLUDE:
                    continue
                if gname.startswith("Battle Formations"):
                    for e in _kids_entries(group):
                        if _out_of_season(e, handbooks, years):
                            continue
                        formations[e.get("name", "").strip()] = _abilities(e, e.get("name", "").strip())
                    continue
                if gname in LORE_GROUPS:
                    for e in _kids_entries(group):
                        lname = e.get("name", "").strip()
                        if abil := lore_abilities(e, lname):   # nothing left: another season's lore
                            lores[lname] = abil
                    continue
                for e in entries_under(group):
                    ename = e.get("name", "").strip()
                    abil = _abilities(e, ename)
                    if not abil:
                        continue
                    if ename in enhancements:
                        if not same_text(enhancements[ename][1], abil):
                            ambiguous.setdefault(ename, []).append(abil)  # only an error if a list actually picks it
                        continue
                    enhancements[ename] = (gname, abil)

    # universal lores (Primal Energy, Forbidden Power, ...) live in Lores.cat
    if "Lores.cat" in roots:
        for holder in _kids(roots["Lores.cat"], "sharedSelectionEntryGroups"):
            for group in _kids(holder, "selectionEntryGroup"):
                lname = group.get("name", "").strip()
                if lname not in lores:
                    abil = lore_abilities(group, lname)
                    if abil:
                        lores[lname] = abil

    battle_traits: list[Ability] = []
    for root in faction_roots:
        for e in root.iter():
            if _ns(e.tag) == "selectionEntry" and (e.get("name") or "").startswith("Battle Traits"):
                battle_traits.extend(_abilities(e, "Battle Trait"))

    tactic_cards: dict[str, TacticCard] = {}
    ror_abilities: dict[str, list[Ability]] = {}
    for r in roots.values():
        for e in r.iter():
            n = (e.get("name") or "").strip()
            if _ns(e.tag) == "selectionEntry" and n.startswith("Regiment of Renown:"):
                rname = n.split(":", 1)[1].strip()
                abil = [_ability(p, rname) for p in e.iter()
                        if _ns(p.tag) == "profile" and (p.get("typeName") or "").startswith("Ability")]
                if abil:
                    ror_abilities.setdefault(rname, abil)
        for p in _profiles(r):
            if p.get("typeName") == "Battle Tactic Card":
                card = _card(p)
                tactic_cards.setdefault(card.name, card)

    meta = {}
    if (data_dir / "meta.json").exists():
        meta = json.loads((data_dir / "meta.json").read_text())
    return Catalog(faction=faction, units=units, enhancements=enhancements, formations=formations,
                   battle_traits=battle_traits, lores=lores, tactic_cards=tactic_cards,
                   all_units=all_units, ref=meta.get("ref", ""), sha=meta.get("sha"),
                   date=meta.get("date"), ror_abilities=ror_abilities, ambiguous=ambiguous)


def _kids_entries(group: ET.Element) -> list[ET.Element]:
    out = []
    for holder in _kids(group, "selectionEntries"):
        out.extend(_kids(holder, "selectionEntry"))
    return out
