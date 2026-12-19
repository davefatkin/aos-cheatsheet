"""Parse a list export from the GW AoS app or Sigdex into a ListSpec.

The header is read by content, not position: app versions and Sigdex differ in where the
name, points, faction, and formation go, and in separators between sections.
"""
from __future__ import annotations

import re

from aoscs.model import ListSpec, RoREntry, UnitEntry

_POINTS = re.compile(r"^(.*?)\s*(\d+)/(\d+) pts$")
_UNIT = re.compile(r"^(.+?) \((\d+)\)$")
_ENH_COST = re.compile(r"^(.+?)\s*(?:-\s*\((\d+)\)\s*Points|\((\d+)(?:\s*pts)?\))$")
_WARGEAR = re.compile(r"^\d+\s*x?\s+(.+)$")
_REGIMENT = re.compile(r"^(General's Regiment|Regiment \d+|Auxiliary Units|Auxiliary)$", re.I)
_NAME_POINTS = re.compile(r"^(.*?)\s*\((\d+) points\)(?:\s*-\s*✦?\s*(.+))?$")   # New Recruit
_KEYED_POINTS = re.compile(r"^Points:\s*(\d+)/(\d+) points$")                     # War Nexus
_MODEL_COUNT = re.compile(r"^\d+x\s+")
_APPS = (("sigdex", "sigdex"), ("war nexus", "warnexus"), ("new recruit", "newrecruit"), ("newrecruit", "newrecruit"),
         ("warhammer age of sigmar", "gw"))
_LORE = re.compile(r"^(Spell|Prayer|Manifestation) Lore\s*[-:]\s*(.+)$")
_TACTICS = re.compile(r"^Battle Tactics?(?: Cards?)?\s*[:-]\s*(.+)$")
_COST_SUFFIX = re.compile(r"\s*\(\d+(?: Points| pts)?\)$")
_SEPARATOR = re.compile(r"^(?:-{3,}|`{3,}|={3,})$")
_IGNORED = re.compile(r"^(?:Wounds|Auxiliaries): ?\d+(?: \(\+\d+ Points\))?$")
FOLDS_ENHANCEMENTS = {"gw", "newrecruit"}   # apps whose unit points already include enhancement costs
_INVISIBLE = re.compile("[\u200b-\u200f\u2060-\u2064\ufeff]")
_BULLETS = ("•", "*")


def _clean(text: str) -> list[str]:
    text = _INVISIBLE.sub("", text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " "))
    out = []
    for line in text.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        if line and not _SEPARATOR.match(line):
            out.append(line)
    return out


def _strip_cost(name: str) -> str:
    return _COST_SUFFIX.sub("", name).strip()


def parse_export(text: str, known: dict[str, set[str]] | None = None) -> ListSpec:
    """Parse an export. `known` maps faction names to their Army of Renown names, when available."""
    lines = _clean(text)
    if not lines:
        raise ValueError("empty list export")
    known = known or {}
    known_norm = {f.lower(): f for f in known}

    spec = ListSpec(
        name="", points=None, limit=None, faction="", formation=None,
        ghb=None, drops=None, spell_lore=None, prayer_lore=None, manifestation_lore=None,
        tactic_cards=[], units=[], ror=[], faction_terrain=[], app="", app_version="",
        unparsed=[],
    )

    section: str | None = None  # None = header | regiment name | "ror" | "terrain" | "version"
    current_unit: UnitEntry | None = None
    current_ror: RoREntry | None = None
    version: list[str] = []
    free: list[str] = []          # header lines no rule claimed: name, faction, formation, AoR
    aor_next = False              # an "Army of Renown" line marks the pipe line's second field
    last_key: str | None = None   # header line just read, for bullets that continue it

    for line in lines:
        if section == "version":
            version.append(line)
            continue
        if line.startswith("Created with"):
            spec.app = next((app for key, app in _APPS if key in line.lower()), "other")
            section = "version"
            continue
        if m := _REGIMENT.match(line):
            heading = m.group(1).lower()
            section = ("Auxiliary Units" if heading.startswith("auxiliary") else
                       "General's Regiment" if heading.startswith("general") else "Regiment " + heading.split()[-1])
            current_unit = current_ror = None
            continue
        if line.lower() == "regiments of renown":
            section, current_unit, current_ror = "ror", None, None
            continue
        if line.lower() == "faction terrain":
            section, current_unit, current_ror = "terrain", None, None
            continue
        if m := re.match(r"^Faction Terrain\s*:\s*(.+)$", line):
            spec.faction_terrain.append(_strip_cost(m.group(1)))
            continue

        if section is None:  # header
            if m := _KEYED_POINTS.match(line):
                spec.points, spec.limit = int(m.group(1)), int(m.group(2))
                continue
            if not spec.name and (m := _NAME_POINTS.match(line)):
                spec.name, spec.points = m.group(1), int(m.group(2))
                if m.group(3):
                    spec.ghb = m.group(3).strip()
                continue
            if line.startswith(_BULLETS) and last_key == "tactics":   # New Recruit: one card per bullet
                spec.tactic_cards.append(line.lstrip("•*").strip())
                continue
            last_key = None
            if m := _POINTS.match(line):
                spec.points, spec.limit = int(m.group(2)), int(m.group(3))
                if m.group(1):
                    spec.name = m.group(1)
                elif free and not spec.name:
                    spec.name = free.pop(0)   # the name sat on the line before the points
                continue
            if "|" in line:
                parts = [p.strip() for p in line.split("|") if p.strip() and not p.strip().startswith("Grand Alliance")]
                # split factions keep their old parent first: "Orruk Warclans | Ironjawz | Ironjawz Brawl"
                if len(parts) > 1 and parts[0].lower() not in known_norm and parts[1].lower() in known_norm:
                    parts = parts[1:]
                if parts:
                    spec.faction = parts[0]
                if len(parts) > 1:
                    spec.formation = parts[1]
                continue
            if line == "Army of Renown":
                aor_next = True
                continue
            if m := re.match(r"^Army of Renown\s*[-:]\s*(.+)$", line):
                spec.army_of_renown = m.group(1).strip()
                continue
            if m := re.match(r"^(Faction|Battle Formation|Grand Alliance)\s*:\s*(.+)$", line):
                if m.group(1) == "Faction":
                    spec.faction = m.group(2).strip()
                elif m.group(1) == "Battle Formation":
                    spec.formation = m.group(2).strip()
                continue
            if line.startswith("General's Handbook"):
                spec.ghb = line
                continue
            if m := re.match(r"^Drops: ?(\d+)", line):
                spec.drops = int(m.group(1))
                continue
            if _IGNORED.match(line):
                continue
            if m := _LORE.match(line):
                setattr(spec, f"{m.group(1).lower()}_lore", _strip_cost(m.group(2)))
                continue
            if m := _TACTICS.match(line):
                spec.tactic_cards = [c.strip() for c in re.split(r",| and | / ", m.group(1)) if c.strip()]
                last_key = "tactics"
                continue
            free.append(line)
            continue

        if section == "ror":
            if m := _UNIT.match(line):
                current_ror = RoREntry(m.group(1), int(m.group(2)), [])
                spec.ror.append(current_ror)
            elif current_ror is not None:
                current_ror.members.append(line)
            else:
                spec.unparsed.append(line)
            continue
        if section == "terrain":
            spec.faction_terrain.append(_strip_cost(line))
            continue
        # a regiment
        if line.startswith("- Options:") and current_unit is not None:    # War Nexus wargear
            for item in line.split(":", 1)[1].split(","):
                if item.strip():
                    current_unit.wargear.append(_MODEL_COUNT.sub("", item.strip()))
            continue
        if line.startswith(_BULLETS) or line.startswith("- "):
            opt = line.lstrip("•*-").strip()
            if current_unit is None:
                spec.unparsed.append(line)
            elif opt == "General":
                current_unit.general = True
            elif opt == "Reinforced":
                current_unit.reinforced = True
            elif m := _WARGEAR.match(opt):
                current_unit.wargear.append(m.group(1).strip())
            elif m := _ENH_COST.match(opt):
                cost = m.group(2) or m.group(3)
                current_unit.enhancements.append((m.group(1).strip(), int(cost)))
            else:
                current_unit.enhancements.append((opt, None))
            continue
        if m := _UNIT.match(line):
            name = _MODEL_COUNT.sub("", m.group(1))                       # War Nexus: "10x Saurus Guard"
            name = re.sub(r"^SoA ", "Scourge of Aqshy ", name)            # War Nexus shorthand
            current_unit = UnitEntry(name, int(m.group(2)), section)
            spec.units.append(current_unit)
            continue
        spec.unparsed.append(line)

    _assign_free_lines(spec, free, known, known_norm, aor_next)
    spec.app_version = " | ".join(version)
    if spec.app not in FOLDS_ENHANCEMENTS:   # so a unit's points mean the same thing whichever app made the list
        for u in spec.units:
            if u.points is not None:
                u.points += sum(c or 0 for _, c in u.enhancements)
    return spec


def _assign_free_lines(spec: ListSpec, free: list[str], known, known_norm, aor_next: bool) -> None:
    """Name, faction, formation, and Army of Renown from the header lines nothing else claimed."""
    if spec.formation and spec.army_of_renown is None and (
            aor_next or spec.formation in known.get(spec.faction, set())):
        spec.army_of_renown, spec.formation = spec.formation, None   # an Army of Renown in the formation slot
    if not spec.faction:
        # the faction is the known faction name; without a list of factions, the line after the name
        idx = next((i for i, l in enumerate(free) if l.lower() in known_norm), None)
        if idx is None and free:
            idx = 0 if spec.name else (1 if len(free) > 1 else 0)
        if idx is not None:
            before = free[:idx]
            if not spec.name and before:
                spec.name = before.pop(0)
            spec.unparsed.extend(before)          # anything else above the faction line
            spec.faction = known_norm.get(free[idx].lower(), free[idx])
            free = free[idx + 1:]
    elif free and not spec.name:
        spec.name = free.pop(0)
    if free and free[0] == spec.name:
        free = free[1:]
    if not spec.tactic_cards:   # older War Nexus: "Card One, Card Two" with no label
        for i, line in enumerate(free):
            if "," in line and ":" not in line:
                spec.tactic_cards = [c.strip() for c in line.split(",") if c.strip()]
                free = free[:i] + free[i + 1:]
                break
    if free and spec.formation is None:
        first = free.pop(0)
        if spec.army_of_renown is None and first in known.get(spec.faction, set()):
            spec.army_of_renown = first
        else:
            spec.formation = first
    spec.unparsed.extend(free)
