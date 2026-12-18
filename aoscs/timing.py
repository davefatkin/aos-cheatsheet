"""Parse an ability's Timing string into phase(s), side, and frequency."""
from __future__ import annotations

import re
from dataclasses import dataclass

PHASES = ("deployment", "start_round", "start_turn", "hero", "movement",
          "shooting", "charge", "combat", "end_turn")

_SIDES = {"your": "your", "enemy": "enemy", "any": "any"}
_FREQ = re.compile(r"^(Once Per (?:Turn|Battle Round|Battle|Phase)(?: \(Army\))?)(?:[,.]\s*|\s+|$)", re.I)
_DECLARED = re.compile(r"^(?:You|Opponent) declared\b", re.I)
_COMMAND = re.compile(r"[‘'\"“]([^’'\"”]+)[’'\"”] command", re.I)
# the core commands' own phases, for reactions to a named command
_COMMAND_PHASES = {
    "rally": ("hero",), "magical intervention": ("hero",), "redeploy": ("movement",),
    "at the double": ("movement",), "covering fire": ("shooting",), "counter-charge": ("charge",),
    "forward to victory": ("charge",), "all-out attack": ("shooting", "combat"),
    "all-out defence": ("shooting", "combat"), "power through": ("end_turn",),
}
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
    if (m := _COMMAND.search(trigger)) and m.group(1).strip().lower() in _COMMAND_PHASES:
        return Timing(raw, _COMMAND_PHASES[m.group(1).strip().lower()], "any", freq, trigger)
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


def _tidy(text: str) -> str:
    """Even out the spacing and spelling slips seen in the data."""
    text = strip_markup(text)
    text = re.sub(r"^On(?:e|ec) Per\b", "Once Per", text, flags=re.I)
    text = text.replace("(Army,)", "(Army)")
    text = re.sub(r"(\w)\(", r"\1 (", text)                                   # "Turn(Army)"
    text = re.sub(r"(Hero|Movement|Shooting|Charge|Combat)Phase", r"\1 Phase", text)
    return text


def _phase(part: str, freq: str | None, raw: str) -> Timing | None:
    low = part.lower().rstrip(".")
    if m := _PHASE.match(part.rstrip(".")):
        return Timing(raw, (m.group(2).lower(),), _SIDES[m.group(1).lower()], freq, None)
    if m := _TURN_EDGE.match(part.rstrip(".")):
        phase = "start_turn" if m.group(1).lower() == "start" else "end_turn"
        return Timing(raw, (phase,), _SIDES[m.group(2).lower()], freq, None)
    if low == "deployment phase":
        return Timing(raw, ("deployment",), "any", freq, None)
    if low in ("start of battle round", "start of first battle round"):
        return Timing(raw, ("start_round",), "any", freq, None)
    if low == "end of final battle round":
        return Timing(raw, ("end_turn",), "any", freq, None)
    return None


def parse_timing(raw: str | None) -> Timing:
    raw = re.sub(r"\s+", " ", (raw or "").replace("\u00a0", " ")).strip()
    if not raw or raw.lower() == "passive":
        return Timing(raw, (), None, None, None, passive=True)
    rest = _tidy(raw)
    freq = None
    if m := _FREQ.match(rest):
        freq = m.group(1).title()
        rest = rest[m.end():]
    if _DECLARED.match(rest):                       # a reaction missing its "Reaction:" label
        rest = "Reaction: " + rest
    phase_part, _, trigger = rest.partition("Reaction:")
    phase_part = phase_part.strip().rstrip(",").strip()
    if trigger:
        reaction = _reaction(raw, freq, trigger)
        if phase_part and (placed := _phase(phase_part, freq, raw)):   # "Your Shooting Phase, Reaction: ..."
            return Timing(raw, placed.phases, placed.side, freq, reaction.reaction, reaction.ref_ability)
        return reaction
    return _phase(phase_part, freq, raw) or Timing(raw, (), None, freq, None, unknown=True)
