"""Arrange a resolved Army into sheet sections: by phase, split your turn / enemy turn."""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass

from aoscs.model import Ability, Army, Block, Entry, Section, Sheet
from aoscs.overrides import canon
from aoscs.resolve import normalize

PHASE_TITLES = {
    "start_turn": "Start of Turn", "hero": "Hero Phase", "movement": "Movement Phase",
    "shooting": "Shooting Phase", "charge": "Charge Phase", "combat": "Combat Phase",
    "end_turn": "End of Turn",
}
SETUP_TITLES = {"deployment": "Deployment", "start_round": "Start of Battle Round"}
SPELLS = "Spells & Prayers"
ANY, YOUR, ENEMY = "Any turn", "Your turn", "Enemy turn"


@dataclass
class Options:
    core: bool = True
    tactics: bool = True
    warscrolls: bool = True
    notes: str | None = None


def merge_label(names: list[str]) -> str:
    names = list(dict.fromkeys(names))
    if len(names) == 1:
        return names[0].upper()
    split = [n.split() for n in names]
    prefix: list[str] = []
    for words in zip(*split):
        if all(w.lower() == words[0].lower() for w in words):
            prefix.append(words[0])
        else:
            break
    lowered = [w.lower() for w in prefix]
    if "with" in lowered:
        cut = lowered.index("with")
        head, rests = prefix[:cut], [" ".join(s[cut + 1:]) for s in split]
    else:
        head, rests = prefix, [" ".join(s[len(prefix):]) for s in split]
    if head and all(rests):
        return f"{' '.join(head)} ({' / '.join(rests)})".upper()
    return " / ".join(names).upper()


def _freq_badge(freq: str | None) -> str | None:
    if not freq:
        return None
    f = freq.lower()
    unit = "round" if "battle round" in f else "battle" if "battle" in f else "phase" if "phase" in f else "turn"
    return f"1/{unit}" + (" (army)" if "(army)" in f else "")


def _badge(a: Ability) -> str | None:
    parts = []
    if a.casting_value:
        parts.append(f"CV {a.casting_value}")
    if a.chanting_value:
        parts.append(f"CV {a.chanting_value}")
    if a.command_cost and a.origin != "core":  # core labels already carry the CP cost
        parts.append(f"{a.command_cost} CP")
    if fb := _freq_badge(a.timing.frequency):
        parts.append(fb)
    return " · ".join(parts) or None


def _sides(side: str | None) -> list[str]:
    return [ANY] if side in (None, "any") else [YOUR] if side == "your" else [ENEMY]


def app_label(app: str, version_line: str) -> str:
    """'GW app 1.42.0, data 514' from the export's version lines."""
    name = {"gw": "GW app", "sigdex": "Sigdex", "warnexus": "War Nexus", "newrecruit": "New Recruit"}.get(app, app)
    fields = dict(re.findall(r"([A-Za-z ]+?):\s*([^|]+)", version_line))
    fields = {k.strip().lower(): v.strip() for k, v in fields.items()}
    version = fields.get("app") or fields.get("app version")
    data = fields.get("data") or fields.get("data version")
    return name + (f" {version}" if version else "") + (f", data {data}" if data else "")


def _without_core(item):
    item = copy.deepcopy(item)
    ws = getattr(item, "warscroll", item)
    ws.abilities = [a for a in ws.abilities if a.origin != "core"]
    return item


def build_sheet(army: Army, core: list[Ability], opts: Options, footer: str) -> Sheet:
    warnings: list[str] = []
    casters_w = [u.warscroll.name for u in army.units if any(k.upper().startswith("WIZARD") for k in u.warscroll.keywords)]
    casters_p = [u.warscroll.name for u in army.units if any(k.upper().startswith("PRIEST") for k in u.warscroll.keywords)]
    lore_names = {a.label for a in army.spells + army.prayers}

    # (ability, display label). Passives of units/manifestations/terrain stay in warscroll blocks
    items: list[tuple[Ability, str]] = []
    always: list[tuple[Ability, str]] = []
    for u in army.units:
        items += [(a, a.label) for a in u.warscroll.abilities if not a.timing.passive or a.extra_phases]
    for w in army.manifestations + army.terrain:
        items += [(a, a.label) for a in w.abilities if not a.timing.passive or a.extra_phases]
    for unit, _enh, abil in army.enhancements:
        for a in abil:
            (always if a.timing.passive else items).append((a, unit))
            if a.timing.passive and a.extra_phases:
                items.append((a, unit))
    for a in army.formation + army.battle_traits + army.ror_abilities:
        (always if a.timing.passive else items).append((a, a.label))
        if a.timing.passive and a.extra_phases:
            items.append((a, a.label))
    for a in army.spells + army.prayers:
        casters = casters_p if a.chanting_value else casters_w
        items.append((a, f"{a.label} ({', '.join(casters)})" if casters else a.label))
    if opts.core:
        items += [(a, a.label) for a in core]

    # where each ability name lives, for reactions to a named ability
    placed_by_name: dict[str, list[tuple[str, str]]] = {}

    def placements(a: Ability) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if not a.timing.passive:
            for ph in a.timing.phases:
                for side in _sides(a.timing.side):
                    out.append((ph, side))
        for spec in a.extra_phases:
            ph, _, side = spec.partition(":")
            for s in _sides(side or "any"):
                out.append((ph, s))
        return out

    for a, _ in items:
        if a.timing.phases:
            placed_by_name.setdefault(normalize(a.name), []).extend(placements(a))

    grid: dict[tuple[str, str], list[Entry]] = {}

    def put(key: tuple[str, str], a: Ability, label: str):
        grid.setdefault(key, []).append(Entry(label, a, _badge(a)))

    for a, label in items:
        spots = placements(a)
        if not spots and a.timing.ref_ability:
            spots = placed_by_name.get(normalize(a.timing.ref_ability), [])
        if a.timing.unknown and not spots:
            put(("other", "Other"), a, label)
            warnings.append(f"unknown timing for '{a.name}' ({label}): {a.timing.raw!r}")
            continue
        if not spots:
            put(("reactions", "Reactions"), a, label)
            continue
        for ph, side in dict.fromkeys(spots):
            if ph in SETUP_TITLES:
                put(("setup", SETUP_TITLES[ph]), a, label)
            elif (a.casting_value or a.chanting_value) and ph == "hero" and side in (YOUR, ANY):
                put(("hero", SPELLS), a, label)
            else:
                put((ph, side), a, label)

    def merged(entries: list[Entry]) -> list[Entry]:
        groups: dict[tuple, list[Entry]] = {}
        for e in entries:
            k = (e.ability.name, canon(e.ability.effect), canon(e.ability.declare), e.ability.timing.raw)
            groups.setdefault(k, []).append(e)
        out = []
        for g in groups.values():
            labels = [x.label for x in g]
            label = merge_label(labels) if len(set(labels)) > 1 else labels[0].upper()
            out.append(Entry(label, g[0].ability, g[0].badge))
        return out

    sections: list[Section] = []
    setup_blocks = [Block(t, merged(grid[("setup", t)])) for t in SETUP_TITLES.values() if grid.get(("setup", t))]
    if setup_blocks:
        sections.append(Section("setup", "Setup", setup_blocks))
    if always:
        sections.append(Section("always", "Always On",
                                [Block("Always on", merged([Entry(l, a, _badge(a)) for a, l in always]))]))
    for ph, title in PHASE_TITLES.items():
        blocks = [Block(b, merged(grid[(ph, b)])) for b in (SPELLS, ANY, YOUR, ENEMY) if grid.get((ph, b))]
        if blocks:
            sections.append(Section(ph, title, blocks))
    for key, title in (("reactions", "Reactions"), ("other", "Other")):
        if grid.get((key, title)):
            sections.append(Section(key, title, [Block(title, merged(grid[(key, title)]))]))

    spec = army.spec
    header = {
        "name": spec.name,
        "faction": spec.faction,
        "formation": spec.formation or "",
        "points": f"{spec.points}/{spec.limit}" if spec.points is not None else "",
        "drops": str(spec.drops or ""),
        "app": app_label(spec.app, spec.app_version),
    }
    warscrolls = ([*army.units, *army.manifestations, *army.terrain] if opts.warscrolls else [])
    if not opts.core:  # core keyword rules (Champion, Musician...) go with the core rules
        warscrolls = [_without_core(w) for w in warscrolls]
    return Sheet(header=header, sections=sections, warscrolls=warscrolls,
                 tactic_cards=list(army.tactic_cards) if opts.tactics else [], notes=opts.notes,
                 footer=footer, warnings=warnings)
