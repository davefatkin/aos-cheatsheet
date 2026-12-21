"""Dataclasses shared across the pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field


# --- list export -----------------------------------------------------------

@dataclass
class UnitEntry:
    name: str
    points: int | None
    regiment: str
    general: bool = False
    reinforced: bool = False
    enhancements: list[tuple[str, int | None]] = field(default_factory=list)
    wargear: list[str] = field(default_factory=list)   # "1x Weapon" option lines; not shown


@dataclass
class RoREntry:
    name: str
    points: int | None
    members: list[str]


@dataclass
class ListSpec:
    name: str
    points: int | None
    limit: int | None
    faction: str
    formation: str | None
    ghb: str | None
    drops: int | None
    spell_lore: str | None
    prayer_lore: str | None
    manifestation_lore: str | None
    tactic_cards: list[str]
    units: list[UnitEntry]
    ror: list[RoREntry]
    faction_terrain: list[str]
    app: str
    app_version: str
    unparsed: list[str]
    army_of_renown: str | None = None


# --- rules data --------------------------------------------------------------

from aoscs.timing import Timing  # noqa: E402


@dataclass
class Ability:
    name: str
    label: str
    timing: Timing
    declare: str = ""
    effect: str = ""
    keywords: str = ""
    casting_value: str | None = None
    chanting_value: str | None = None
    command_cost: str | None = None
    used_by: str = ""
    origin: str = "data"  # data | pdf | manual | core
    overridden: bool = False
    cite: str | None = None
    extra_phases: list[str] = field(default_factory=list)  # "phase:side" placements from overrides


@dataclass
class Weapon:
    name: str
    kind: str  # melee | ranged
    rng: str
    atk: str
    hit: str
    wnd: str
    rnd: str
    dmg: str
    abilities: str


@dataclass
class Warscroll:
    id: str
    name: str
    kind: str  # unit | manifestation | terrain
    move: str
    health: str
    save: str
    control: str | None
    ward: str | None
    banishment: str | None
    keywords: list[str]
    weapons: list[Weapon]
    abilities: list[Ability]
    models_min: int | None
    cost: int | None
    data_name: str | None = None  # the aos-data name when the sheet shows the export's name
    options: list[str] = field(default_factory=list)  # wargear/champion choices, not enhancements


@dataclass
class TacticCard:
    name: str
    card: str
    tiers: list[tuple[str, str]]


@dataclass
class Catalog:
    faction: str
    units: dict[str, Warscroll]
    enhancements: dict[str, tuple[str, list[Ability]]]
    formations: dict[str, list[Ability]]
    battle_traits: list[Ability]
    lores: dict[str, list[Ability]]
    tactic_cards: dict[str, TacticCard]
    all_units: dict[str, list[Warscroll]]
    ref: str
    sha: str | None
    date: str | None
    ror_abilities: dict[str, list[Ability]] = field(default_factory=dict)
    ambiguous: dict[str, list[list[Ability]]] = field(default_factory=dict)  # enhancement -> its other texts


# --- resolved army -------------------------------------------------------------

@dataclass
class ArmyUnit:
    entry: UnitEntry
    warscroll: Warscroll
    count: int = 1
    regiments: list[str] = field(default_factory=list)  # one per copy in the list
    entries: list[UnitEntry] = field(default_factory=list)  # one per copy, when copies differ
    enhancements: list[str] = field(default_factory=list)  # names of the enhancements this unit carries


@dataclass
class Army:
    spec: ListSpec
    units: list[ArmyUnit]
    enhancements: list[tuple[str, str, list[Ability]]]  # (unit name, enhancement, abilities)
    formation: list[Ability]
    battle_traits: list[Ability]
    spells: list[Ability]
    prayers: list[Ability]
    manifestations: list[Warscroll]
    terrain: list[Warscroll]
    tactic_cards: list[TacticCard]
    warnings: list[str]
    ror_abilities: list[Ability] = field(default_factory=list)
    settled: set[str] = field(default_factory=set)  # ambiguous enhancements that an override decided


# --- sheet -----------------------------------------------------------------------

@dataclass
class Entry:
    label: str
    ability: Ability
    badge: str | None = None


@dataclass
class Block:
    title: str
    entries: list[Entry]


@dataclass
class Section:
    key: str
    title: str
    blocks: list[Block]


@dataclass
class Sheet:
    header: dict[str, str]
    sections: list[Section]
    warscrolls: list  # ArmyUnit | Warscroll
    tactic_cards: list[TacticCard]
    notes: str | None
    footer: str
    warnings: list[str] = field(default_factory=list)
