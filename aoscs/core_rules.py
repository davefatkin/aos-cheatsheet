"""Load local/core-rules.md: core abilities extracted (verbatim) from GW's Core Rules PDF."""
from __future__ import annotations

import re
from pathlib import Path

from aoscs.model import Ability
from aoscs.overrides import Override
from aoscs.timing import parse_timing

KEYS = ("Timing", "Command", "Used By", "Declare", "Effect", "Source")
_KEY = re.compile(r"^(" + "|".join(re.escape(k) for k in KEYS) + r"):\s*(.*)$")


def _entries(path: Path) -> list[tuple[str, dict[str, str]]]:
    path = Path(path)
    if not path.exists():
        return []
    out: list[tuple[str, dict[str, str]]] = []
    current: dict[str, str] | None = None
    last_key: str | None = None
    for line in path.read_text().splitlines():
        if line.startswith("### "):
            current, last_key = {}, None
            out.append((line[4:].strip(), current))
            continue
        if current is None:
            continue
        if m := _KEY.match(line):
            last_key = m.group(1)
            current[last_key] = m.group(2).strip()
        elif line.strip() and last_key:
            current[last_key] = _join(current[last_key], line.strip())
    return out


def _join(text: str, line: str) -> str:
    """Rejoin PDF soft wraps; keep breaks before bullets and after a finished bullet item."""
    last = text.rsplit("\n", 1)[-1]
    if line.startswith("•") or (last.startswith("•") and last.rstrip().endswith(".") and line[:1].isupper()):
        return text + "\n" + line
    return text + " " + line


def _source(value: str) -> tuple[str, int | None]:
    sid, _, page = value.partition(" p")
    return sid.strip(), (int(page) if page.strip().isdigit() else None)


def load_core_rules(path: Path) -> list[Ability]:
    abilities = []
    for name, f in _entries(path):
        cost = f.get("Command") or None
        abilities.append(Ability(
            name=name,
            label="Core" + (f" · {cost} CP" if cost else ""),
            timing=parse_timing(f.get("Timing")),
            declare=f.get("Declare", ""),
            effect=f.get("Effect", ""),
            command_cost=cost,
            used_by=f.get("Used By", ""),
            origin="core",
            cite=f.get("Source") or None,
        ))
    return abilities


def core_overrides(path: Path) -> list[Override]:
    """Expose each entry to the verbatim validator."""
    out = []
    for name, f in _entries(path):
        sid, page = _source(f.get("Source", ""))
        # no Source line → not "manual": the validator must refuse it (core text only comes from the PDF)
        out.append(Override(target="core:", ability=name, action="add", source=sid or "(no Source)", page=page,
                            timing=f.get("Timing"), used_by=f.get("Used By"), declare=f.get("Declare"),
                            effect=f.get("Effect")))
    return out
