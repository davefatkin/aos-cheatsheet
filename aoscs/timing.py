"""Parse an ability's Timing string into phase(s), side, and frequency."""
from __future__ import annotations

import re
from dataclasses import dataclass

PHASES = ("deployment", "start_round", "start_turn", "hero", "movement",
          "shooting", "charge", "combat", "end_turn")

_SIDES = {"your": "your", "enemy": "enemy", "any": "any"}
_FREQ = re.compile(r"^(Once Per (?:Turn|Battle Round|Battle)(?: \(Army\))?)(?:[,.]\s*|\s+)", re.I)
_PHASE = re.compile(r"^(Your|Enemy|Any) (Hero|Movement|Shooting|Charge|Combat) Phase$", re.I)
_TURN_EDGE = re.compile(r"^(Start|End) of (Your|Enemy|Any) Turn$", re.I)
_QUOTED = re.compile(r"[‘'\"“]([^’'\"”]+)[’'\"”] ability")

# reaction trigger word -> phases, checked in order
_TRIGGERS = (
    (re.compile(r"\bfight\b", re.I), ("combat",)),
    (re.compile(r"\battack\b", re.I), ("shooting", "combat")),
    (re.compile(r"\bshoot\b", re.I), ("shooting",)),
    (re.compile(r"\b(spell|prayer|cast(?:ing)?|chant(?:ing)?|unbind(?:ing)?)\b", re.I), ("hero",)),
    (re.compile(r"\bcharge\b", re.I), ("charge",)),
    (re.compile(r"\b(run|retreat|move)\b", re.I), ("movement",)),
)
_MAGIC = re.compile(r"\b(spell|prayer|cast(?:ing)?|chant(?:ing)?|unbind(?:ing)?)\b", re.I)


@dataclass(frozen=True)
class Timing:
    raw: str
    phases: tuple[str, ...]
    side: str | None  # "your" | "enemy" | "any"
    frequency: str | None
    reaction: str | None
    ref_ability: str | None = None
    passive: bool = False
    unknown: bool = False


def strip_markup(text: str) -> str:
    return text.replace("**", "").replace("^^", "")


def _reaction(raw: str, freq: str | None, trigger: str) -> Timing:
    trigger = strip_markup(trigger).strip()
    ref = None
    if m := _QUOTED.search(trigger):
        ref = m.group(1).strip()
    phases: tuple[str, ...] = ()
    for rx, ph in _TRIGGERS:
        if rx.search(trigger):
            phases = ph
            break
    # Who declared the trigger is not whose turn it is: default to both turns,
    # except spell/prayer triggers, which belong to the caster's hero phase.
    side = "any"
    if _MAGIC.search(trigger):
        side = "enemy" if trigger.lower().startswith("opponent") else "your"
    elif ref is not None:
        side = "enemy" if trigger.lower().startswith("opponent") else "your"
    return Timing(raw, phases, side, freq, trigger, ref_ability=ref)


def parse_timing(raw: str | None) -> Timing:
    raw = re.sub(r"\s+", " ", (raw or "").replace("\u00a0", " ")).strip()
    if not raw or raw.lower() == "passive":
        return Timing(raw, (), None, None, None, passive=True)
    rest = strip_markup(raw)
    freq = None
    if m := _FREQ.match(rest):
        freq = m.group(1).title()
        rest = rest[m.end():]
    if rest.lower().startswith("reaction:"):
        return _reaction(raw, freq, rest.split(":", 1)[1])
    if m := _PHASE.match(rest):
        return Timing(raw, (m.group(2).lower(),), _SIDES[m.group(1).lower()], freq, None)
    if m := _TURN_EDGE.match(rest):
        phase = "start_turn" if m.group(1).lower() == "start" else "end_turn"
        return Timing(raw, (phase,), _SIDES[m.group(2).lower()], freq, None)
    if rest.lower() == "deployment phase":
        return Timing(raw, ("deployment",), "any", freq, None)
    if rest.lower() == "start of battle round":
        return Timing(raw, ("start_round",), "any", freq, None)
    return Timing(raw, (), None, freq, None, unknown=True)
