"""Parse a list export from the GW AoS app or Sigdex into a ListSpec."""
from __future__ import annotations

import re

from aoscs.model import ListSpec, RoREntry, UnitEntry

_HEADER = re.compile(r"^(.*) (\d+)/(\d+) pts$")
_UNIT = re.compile(r"^(.+?) \((\d+)\)$")
_ENH_COST = re.compile(r"^(.+?)\s*(?:-\s*\((\d+)\)\s*Points|\((\d+)\))$")
_REGIMENT = re.compile(r"^(General's Regiment|Regiment \d+)$")
_LORE = re.compile(r"^(Spell|Prayer|Manifestation) Lore - (.+)$")


def _clean(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    return [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]


def parse_export(text: str) -> ListSpec:
    lines = [l for l in _clean(text)]
    nonblank = [l for l in lines if l]
    if not nonblank:
        raise ValueError("empty list export")

    name, points, limit = nonblank[0], None, None
    m = _HEADER.match(nonblank[0])
    if m:
        name, points, limit = m.group(1), int(m.group(2)), int(m.group(3))
    faction = nonblank[1] if len(nonblank) > 1 else ""

    spec = ListSpec(
        name=name, points=points, limit=limit, faction=faction, formation=None,
        ghb=None, drops=None, spell_lore=None, prayer_lore=None, manifestation_lore=None,
        tactic_cards=[], units=[], ror=[], faction_terrain=[], app="", app_version="",
        unparsed=[],
    )

    section: str | None = None  # regiment name | "ror" | "terrain" | "version"
    current_unit: UnitEntry | None = None
    current_ror: RoREntry | None = None
    version: list[str] = []

    for line in nonblank[2:]:
        if section == "version":
            version.append(line)
            continue
        if line.startswith("Created with"):
            spec.app = "sigdex" if "sigdex" in line.lower() else "gw"
            section = "version"
            continue
        if line.startswith("General's Handbook"):
            spec.ghb = line
            continue
        if m := re.match(r"^Army of Renown\s*[-:]\s*(.+)$", line):
            spec.army_of_renown = m.group(1).strip()
            continue
        if m := re.match(r"^Drops: ?(\d+)$", line):
            spec.drops = int(m.group(1))
            continue
        if re.match(r"^Wounds: ?\d+$", line):
            continue
        if m := _LORE.match(line):
            setattr(spec, f"{m.group(1).lower()}_lore", m.group(2))
            continue
        if line.startswith("Battle Tactic Cards:"):
            spec.tactic_cards = [c.strip() for c in line.split(":", 1)[1].split(",") if c.strip()]
            continue
        if _REGIMENT.match(line):
            section, current_unit, current_ror = line, None, None
            continue
        if line == "Regiments of Renown":
            section, current_unit, current_ror = "ror", None, None
            continue
        if line == "Faction Terrain":
            section, current_unit, current_ror = "terrain", None, None
            continue

        if section is None and spec.formation is None and not line.startswith("•") and not _UNIT.match(line):
            spec.formation = line  # the one free-text header line is the battle formation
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
            spec.faction_terrain.append(line)
            continue
        if section is not None:  # a regiment
            if line.startswith("•"):
                opt = line.lstrip("•").strip()
                if current_unit is None:
                    spec.unparsed.append(line)
                elif opt == "General":
                    current_unit.general = True
                elif opt == "Reinforced":
                    current_unit.reinforced = True
                elif m := _ENH_COST.match(opt):
                    cost = m.group(2) or m.group(3)
                    current_unit.enhancements.append((m.group(1).strip(), int(cost)))
                else:
                    current_unit.enhancements.append((opt, None))
                continue
            if m := _UNIT.match(line):
                current_unit = UnitEntry(m.group(1), int(m.group(2)), section)
                spec.units.append(current_unit)
                continue
        spec.unparsed.append(line)

    spec.app_version = " | ".join(version)
    return spec
