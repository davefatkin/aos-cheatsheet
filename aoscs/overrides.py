"""Local overrides (rules text newer than aos-data) and the verbatim validator."""
from __future__ import annotations

import copy
import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from aoscs.model import Ability, Army, TacticCard
from aoscs.timing import parse_timing

TEXT_FIELDS = ("timing", "used_by", "declare", "effect", "keywords")
STAT_FIELDS = ("move", "health", "save", "control", "ward", "banishment")


@dataclass
class Override:
    target: str
    action: str
    source: str = "manual"
    ability: str | None = None
    timing: str | None = None
    declare: str | None = None
    used_by: str | None = None
    effect: str | None = None
    keywords: str | None = None
    casting_value: str | None = None
    chanting_value: str | None = None
    phases: list[str] = field(default_factory=list)
    stats: dict[str, str] = field(default_factory=dict)
    weapon: dict[str, str] = field(default_factory=dict)
    card: str | None = None
    tiers: list[list[str]] = field(default_factory=list)
    page: int | None = None
    check: bool = False

    @property
    def where(self) -> str:
        return self.target + (f" / {self.ability}" if self.ability else "")


def load_overrides(path: Path) -> list[Override]:
    path = Path(path)
    if not path.exists():
        return []
    data = tomllib.loads(path.read_text())
    known = set(Override.__dataclass_fields__)
    out = []
    for row in data.get("override", []):
        extra = set(row) - known
        if extra:
            raise ValueError(f"override {row.get('target')}: unknown keys {sorted(extra)}")
        out.append(Override(**row))
    return out


_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                         "\u2032": "'", "\u2033": '"'})


def canon(text: str) -> str:
    """Compare-friendly text: case, markup, quotes, and spacing don't matter; hyphens and minus signs do."""
    text = text.lower().replace("**", "").replace("^^", "").replace("•", "").replace("\u00ad", "")
    text = text.translate(_QUOTES)
    text = re.sub(r"[\u2010\u2011\u2212]", "-", text)
    return re.sub(r"\s+", "", text)


def _source_variants(text: str) -> list[str]:
    """The source two ways: a hyphen at a line break kept (re-roll) and dropped (lamentiri)."""
    kept = re.sub(r"-[ \t]*\n\s*", "-", text)
    joined = re.sub(r"(?<=[a-z])-[ \t]*\n\s*(?=[a-z])", "", text)
    return [canon(kept), canon(joined)]


def _keywords(value: str) -> list[str]:
    return [k.strip() for k in value.replace("**", "").replace("^^", "").split(",") if k.strip()]


def _texts(ov: Override) -> list[tuple[str, str]]:
    out = [(f, getattr(ov, f)) for f in ("timing", "used_by", "declare", "effect") if getattr(ov, f)]
    if ov.card:
        out.append(("card", ov.card))
    for i, tier in enumerate(ov.tiers):
        for part in tier:
            out.append((f"tiers[{i}]", part))
    return out


def validate(ovs: list[Override], source_text: Callable[[str], str]) -> list[str]:
    errors = []
    for ov in ovs:
        if ov.source == "manual":
            continue
        if ov.source == "(no Source)":
            errors.append(f"{ov.where}: no Source line; core rules must cite an ingested PDF")
            continue
        try:
            hays = _source_variants(source_text(ov.source))
        except FileNotFoundError:
            errors.append(f"{ov.where}: source '{ov.source}' not ingested")
            continue
        where = f" in source {ov.source}" + (f" p{ov.page}" if ov.page else "")
        found = lambda text: any(canon(text) in hay for hay in hays)
        for fname, value in _texts(ov):
            if not found(value):
                errors.append(f"{ov.where}: {fname} not found verbatim{where}")
        if ov.ability and ov.action in ("add", "replace") and not found(ov.ability):
            errors.append(f"{ov.where}: ability name not found{where}")
        for kw in _keywords(ov.keywords or ""):
            if not found(kw):
                errors.append(f"{ov.where}: keyword '{kw}' not found{where}")
    return errors


# --- apply ---------------------------------------------------------------------

def _origin(ov: Override) -> str:
    return "manual" if ov.source == "manual" else "pdf"


def _cite(ov: Override) -> str | None:
    if ov.source == "manual":
        return None
    return ov.source + (f" p{ov.page}" if ov.page else "")


def _ability_lists(army: Army, target: str) -> tuple[list[list[Ability]], object | None]:
    """Return the ability lists the target names, plus the owning object for stats/cards."""
    kind, _, name = target.partition(":")
    name = name.strip()
    if kind == "unit":
        hits = [u.warscroll for u in army.units if name in (u.warscroll.name, u.warscroll.data_name)]
        return [w.abilities for w in hits], (hits[0] if hits else None)
    if kind in ("manifestation", "terrain"):
        pool = army.manifestations if kind == "manifestation" else army.terrain
        hits = [w for w in pool if name in (w.name, w.data_name)]
        return [w.abilities for w in hits], (hits[0] if hits else None)
    if kind == "enhancement":
        hits = [e[2] for e in army.enhancements if e[1] == name]
        return hits, (hits[0] if hits else None)
    if kind == "formation":
        return ([army.formation], army.formation) if army.formation and (
            not name or army.formation[0].label == name) else ([], None)
    if kind == "trait":
        return [army.battle_traits], army.battle_traits
    if kind == "lore":
        spells = [a for a in army.spells + army.prayers if a.label == name]
        return ([army.spells if any(a.label == name for a in army.spells) else army.prayers], True) if spells else ([], None)
    return [], None  # tactic cards are handled in apply()


def _label_for(army: Army, target: str) -> str:
    kind, _, name = target.partition(":")
    if kind == "enhancement":
        for unit, enh, _abil in army.enhancements:
            if enh == name.strip():
                return unit
    if kind == "trait":
        return "Battle Trait"
    return name.strip()


def _same(ab: Ability, ov: Override) -> bool:
    for f in TEXT_FIELDS:
        v = getattr(ov, f)
        if v is None:
            continue
        cur = ab.timing.raw if f == "timing" else getattr(ab, f)
        if canon(v) != canon(cur):
            return False
    return True


def _set_fields(ab: Ability, ov: Override) -> Ability:
    changes = {}
    if ov.timing is not None:
        changes["timing"] = parse_timing(ov.timing)
    for f in ("used_by", "declare", "effect", "keywords", "casting_value", "chanting_value"):
        if getattr(ov, f) is not None:
            changes[f] = getattr(ov, f)
    return replace(ab, **changes, overridden=True, origin=_origin(ov), cite=_cite(ov))


def same_text(a: list[Ability], b: list[Ability]) -> bool:
    return [(x.name, canon(x.effect), canon(x.declare)) for x in a] == \
        [(x.name, canon(x.effect), canon(x.declare)) for x in b]


def settles(name: str, versions: list[list[Ability]], ovs: list[Override]) -> bool:
    """Whether the overrides for this enhancement leave every version the data has of it reading the same."""
    results = []
    for version in versions:
        abilities = list(version)
        for ov in ovs:
            kind, _, target = ov.target.partition(":")
            i = next((i for i, a in enumerate(abilities) if a.name == ov.ability), None)
            if kind != "enhancement" or target.strip() != name or i is None:
                continue
            if ov.action == "remove":
                abilities.pop(i)
            elif ov.action == "replace":
                abilities[i] = _set_fields(abilities[i], ov)
        results.append(abilities)
    return all(same_text(results[0], r) for r in results[1:])


def apply(army: Army, ovs: list[Override]) -> tuple[Army, list[str]]:
    army = copy.deepcopy(army)
    warns: list[str] = []
    for ov in ovs:
        kind = ov.target.partition(":")[0]
        if ov.check:
            warns.append(f"override {ov.where}: values read from an image, please check them")
        if ov.source == "manual":
            warns.append(f"override {ov.where}: hand-typed, not checked against a PDF (marked ‡)")

        if kind == "tactic":
            name = ov.target.partition(":")[2].strip()
            card = next((c for c in army.tactic_cards if c.name == name), None)
            if ov.action == "add" or card is None:
                if ov.action != "add":
                    warns.append(f"override target {ov.target} not in this list")
                    continue
                if name in army.spec.tactic_cards and card is None:
                    army.tactic_cards.append(TacticCard(name, ov.card or "", [tuple(t) for t in ov.tiers]))
                continue
            if ov.action == "remove":
                army.tactic_cards.remove(card)
                continue
            if ov.card is not None:
                card.card = ov.card
            if ov.tiers:
                card.tiers = [tuple(t) for t in ov.tiers]
            continue

        lists, owner = _ability_lists(army, ov.target)
        if owner is None:
            warns.append(f"override target {ov.target} not in this list")
            continue

        if ov.action == "stats":
            if not hasattr(owner, "health"):
                warns.append(f"override {ov.where}: stats only apply to warscrolls")
                continue
            for k, v in ov.stats.items():
                if k not in STAT_FIELDS:
                    warns.append(f"override {ov.where}: unknown stat '{k}'")
                    continue
                setattr(owner, k, v)
            continue

        if ov.action == "weapon":
            if not hasattr(owner, "weapons"):
                warns.append(f"override {ov.where}: weapon only applies to warscrolls")
                continue
            w = next((w for w in owner.weapons if w.name == ov.weapon.get("name")), None)
            if w is None:
                warns.append(f"override {ov.where}: weapon '{ov.weapon.get('name')}' not found")
                continue
            for k, v in ov.weapon.items():
                setattr(w, k, v)
            continue

        if ov.action == "add":
            ab = Ability(name=ov.ability or "", label=_label_for(army, ov.target),
                         timing=parse_timing(ov.timing), declare=ov.declare or "", effect=ov.effect or "",
                         used_by=ov.used_by or "",
                         keywords=ov.keywords or "", casting_value=ov.casting_value,
                         chanting_value=ov.chanting_value, origin=_origin(ov), overridden=True,
                         cite=_cite(ov))
            lists[0].append(ab)
            continue

        hit = False
        for lst in lists:
            for i, ab in enumerate(lst):
                if ab.name != ov.ability:
                    continue
                hit = True
                if ov.action == "remove":
                    lst.pop(i)
                elif ov.action == "replace":
                    settled = kind == "enhancement" and ov.target.partition(":")[2].strip() in army.settled
                    if _same(ab, ov) and not settled:   # a settled one is still needed: the data's other text differs
                        warns.append(f"override {ov.where} matches data; delete it")
                    else:
                        lst[i] = _set_fields(ab, ov)
                elif ov.action == "file_under":
                    lst[i] = replace(ab, extra_phases=list(ov.phases))
                else:
                    warns.append(f"override {ov.where}: unknown action '{ov.action}'")
                break
        if not hit:
            warns.append(f"override {ov.where}: ability not found in {ov.target}")
    return army, warns
