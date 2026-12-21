"""Resolve a ListSpec against a Catalog into an Army."""
from __future__ import annotations

import copy
import difflib
import re
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

from aoscs.model import Ability, Army, ArmyUnit, Catalog, ListSpec, UnitEntry, Warscroll
from aoscs.overrides import Override, settles


@dataclass
class Unresolved:
    kind: str
    name: str
    candidates: list[str]


class ResolveError(Exception):
    def __init__(self, unresolved: list[Unresolved]):
        self.unresolved = unresolved
        super().__init__("unresolved: " + ", ".join(f"{u.kind} '{u.name}'" for u in unresolved))


def normalize(name: str) -> str:
    name = name.replace("\u2019", "'").replace("\u2018", "'").replace("`", "'")
    return re.sub(r"\s+", " ", name).strip().lower()


def load_aliases(path: Path) -> dict[str, str]:
    path = Path(path)
    if not path.exists():
        return {}
    data = tomllib.loads(path.read_text())
    return {normalize(k): v for k, v in data.get("aliases", {}).items()}


_VARIANT = re.compile(r"\(scourge of [^)]*\)", re.I)
_SCOURGE_PREFIX = re.compile(r"^(scourge of \w+):? (.+)$", re.I)
_TRAILING_PAREN = re.compile(r"\s*\([^)]*\)$")
_LORE_SUFFIX = re.compile(r"^(.+) ((?:spell|prayer|manifestation) lore)$")


class _Matcher:
    """Exact (normalized) → alias → fuzzy candidates, never auto-applying fuzzy."""

    def __init__(self, names: list[str], aliases: dict[str, str]):
        self.by_norm = {normalize(n): n for n in names}
        self.aliases = aliases

    def find(self, query: str) -> str | None:
        q = normalize(query)
        if q in self.by_norm and (not _VARIANT.search(q) or "scourge of" in q):
            return self.by_norm[q]
        if m := _SCOURGE_PREFIX.match(q):
            base = normalize(self.aliases.get(m.group(2), m.group(2)))   # alias the base name first
            reordered = f"{base} ({m.group(1)})"
            if reordered in self.by_norm:
                return self.by_norm[reordered]
        target = self.aliases.get(q)
        if target and normalize(target) in self.by_norm:
            return self.by_norm[normalize(target)]
        # names apps write differently from the data, each only when it points at one name
        short = [n for k, n in self.by_norm.items() if "," in k and k.split(",")[0] == q]
        if len(short) == 1:                       # "Gelgus Pust" -> "Gelgus Pust, the Prince of Sores"
            return short[0]
        if " with " in q:                         # "Hunters of Huanchi with Dartpipes" -> "Hunters of Huanchi"
            base = q.split(" with ")[0]
            if base in self.by_norm and not any(k.startswith(base + " with ") for k in self.by_norm):
                return self.by_norm[base]
        if m := _LORE_SUFFIX.match(q):            # "Taar's Grand Forgehost Spell Lore" -> "Spell Lore: Taar's..."
            flipped = f"{m.group(2)}: {m.group(1)}"
            if flipped in self.by_norm:
                return self.by_norm[flipped]
        if _TRAILING_PAREN.search(q):             # "Benedictions of Sickness (Scourge of Aqshy)"
            return self.find(_TRAILING_PAREN.sub("", query))
        return None

    def candidates(self, query: str) -> list[str]:
        keys = [k for k in self.by_norm if not _VARIANT.search(k) or "scourge of" in normalize(query)]
        return [self.by_norm[k] for k in difflib.get_close_matches(normalize(query), keys, n=3, cutoff=0.5)]


def _relabel(abilities: list[Ability], label: str) -> list[Ability]:
    return [replace(a, label=label) for a in abilities]


def resolve(spec: ListSpec, cat: Catalog, aliases: dict[str, str], overrides: list[Override] | None = None) -> Army:
    """The overrides are only read here, to see whether they settle an enhancement the data has two texts for;
    overrides.apply() is what changes the army."""
    unresolved: list[Unresolved] = []
    warnings: list[str] = []
    settled: set[str] = set()

    unit_m = _Matcher(list(cat.units), aliases)
    any_unit_m = _Matcher(list(cat.all_units), aliases)
    enh_m = _Matcher(list(cat.enhancements), aliases)
    form_m = _Matcher(list(cat.formations), aliases)
    lore_m = _Matcher(list(cat.lores), aliases)
    card_m = _Matcher(list(cat.tactic_cards), aliases)

    def need(kind: str, m: _Matcher, name: str) -> str | None:
        found = m.find(name)
        if found is None:
            unresolved.append(Unresolved(kind, name, m.candidates(name)))
        return found

    units: list[ArmyUnit] = []
    by_ws: dict[str, ArmyUnit] = {}
    enhancements: list[tuple[str, str, list[Ability]]] = []

    def add_unit(entry: UnitEntry, ws: Warscroll):
        if ws.id in by_ws:
            by_ws[ws.id].count += 1
            by_ws[ws.id].regiments.append(entry.regiment)
            by_ws[ws.id].entries.append(entry)
            return
        shown = copy.deepcopy(ws)
        if entry.name and entry.name != ws.name:  # show the name the player's app uses
            shown.data_name, shown.name = ws.name, entry.name
            for a in shown.abilities:
                a.label = entry.name
        au = ArmyUnit(entry, shown, regiments=[entry.regiment], entries=[entry])
        by_ws[ws.id] = au
        units.append(au)

    for entry in spec.units:
        found = need("unit", unit_m, entry.name)
        if found:
            add_unit(entry, cat.units[found])
        for enh, _cost in entry.enhancements:
            if found and enh_m.find(enh) is None and normalize(enh) in {normalize(o) for o in cat.units[found].options}:
                continue  # a wargear or champion choice on the unit, not an enhancement
            e = need("enhancement", enh_m, enh)
            if e and e in cat.ambiguous and settles(e, [cat.enhancements[e][1], *cat.ambiguous[e]], overrides or []):
                settled.add(e)
            if e and e in cat.ambiguous and e not in settled:
                unresolved.append(Unresolved("enhancement", enh, [
                    f"ambiguous: '{e}' has two different texts in the data; add an override for 'enhancement:{e}'"]))
            elif e:
                label = entry.name or found
                enhancements.append((label, e, _relabel(cat.enhancements[e][1], label)))
                if found:
                    by_ws[cat.units[found].id].enhancements.append(e)

    ror_abilities: list[Ability] = []
    ror_m = _Matcher(list(cat.ror_abilities), aliases)
    for r in spec.ror:
        if found := ror_m.find(r.name):
            ror_abilities.extend(replace(a) for a in cat.ror_abilities[found])
        for i, member in enumerate(r.members):
            found = any_unit_m.find(member)
            if found is None:
                unresolved.append(Unresolved("unit", member, any_unit_m.candidates(member)))
                continue
            wss = cat.all_units[found]
            ws = next((w for w in wss if w.health), wss[0])
            # the regiment's points go on its first member's warscroll
            add_unit(UnitEntry(member, r.points if i == 0 else None, f"Regiment of Renown: {r.name}"), ws)

    formation: list[Ability] = []
    if spec.formation:
        f = need("formation", form_m, spec.formation)
        if f:
            formation = _relabel(cat.formations[f], f)

    spells: list[Ability] = []
    prayers: list[Ability] = []
    manifestations: list[Warscroll] = []
    for lore_name, bucket in ((spec.spell_lore, spells), (spec.prayer_lore, prayers),
                              (spec.manifestation_lore, spells)):
        if not lore_name:
            continue
        lore = need("lore", lore_m, lore_name)
        if not lore:
            continue
        for a in cat.lores[lore]:
            bucket.append(replace(a))
            if lore_name == spec.manifestation_lore and a.name.lower().startswith("summon "):
                mname = a.name[len("summon "):]
                found = (unit_m.find(mname) or any_unit_m.find(mname)
                         or any_unit_m.find("The " + mname))   # "Summon Burning Head" -> "The Burning Head"
                if found:
                    src = cat.units.get(found) or cat.all_units[found][0]
                    manifestations.append(copy.deepcopy(src))
                else:
                    warnings.append(f"manifestation '{mname}' (from {a.name}) not found in data")

    terrain: list[Warscroll] = []
    for t in spec.faction_terrain:
        found = need("terrain", unit_m, t)
        if found:
            terrain.append(copy.deepcopy(cat.units[found]))

    cards = []
    for c in spec.tactic_cards:
        found = card_m.find(c)
        if found:
            cards.append(cat.tactic_cards[found])
        else:
            warnings.append(f"battle tactic card '{c}' not found in data; left off")

    if unresolved:
        raise ResolveError(unresolved)

    return Army(spec=spec, units=units, enhancements=enhancements, formation=formation,
                battle_traits=[replace(a) for a in cat.battle_traits], spells=spells, prayers=prayers,
                manifestations=manifestations, terrain=terrain, tactic_cards=cards, warnings=warnings,
                ror_abilities=ror_abilities, settled=settled)
