from aoscs.core_rules import core_overrides, load_core_rules
from aoscs.overrides import validate

SAMPLE = """# Core rules (local, from GW Core Rules PDF)

### LOREM COMMAND
Timing: Any Combat Phase
Command: 1
Used By: Lorem unit using it.
Effect: Lorem ipsum effect one,
continued on a second line.
Source: abcd1234 p31

### IPSUM REACTION
Timing: Reaction: Opponent declared an Attack ability
Declare: Lorem declare.
Effect: Lorem effect two.
• bullet one
Source: abcd1234 p31
"""

SOURCE = ("LOREM COMMAND: flavour. Used By: Lorem unit using it. Effect: Lorem ipsum effect one,\n"
          "continued on a second line. IPSUM REACTION Declare: Lorem declare. Effect: Lorem effect two.\n"
          "• bullet one Any Combat Phase Reaction: Opponent declared an Attack ability")


def test_load_core_rules(tmp_path):
    p = tmp_path / "core-rules.md"
    p.write_text(SAMPLE)
    abil = load_core_rules(p)
    assert [a.name for a in abil] == ["LOREM COMMAND", "IPSUM REACTION"]
    a, b = abil
    assert a.timing.phases == ("combat",) and a.label == "Core · 1 CP" and a.command_cost == "1"
    assert a.used_by == "Lorem unit using it."
    assert a.effect == "Lorem ipsum effect one, continued on a second line."  # soft wraps rejoined
    assert a.origin == "core" and a.cite == "abcd1234 p31"
    assert b.label == "Core" and b.timing.phases == ("shooting", "combat") and b.effect.endswith("\n• bullet one")


def test_bullets_and_paragraph_after_list_keep_breaks(tmp_path):
    p = tmp_path / "core-rules.md"
    p.write_text("### X\nTiming: Any Hero Phase\nEffect: Lorem the\nfollowing ways:\n• one item\ncontinues here.\n"
                 "• two item.\nAfter the list sentence\nwraps.\nSource: m p1\n")
    assert load_core_rules(p)[0].effect == (
        "Lorem the following ways:\n• one item continues here.\n• two item.\nAfter the list sentence wraps.")


def test_core_overrides_validate(tmp_path):
    p = tmp_path / "core-rules.md"
    p.write_text(SAMPLE)
    ovs = core_overrides(p)
    assert [o.source for o in ovs] == ["abcd1234", "abcd1234"] and ovs[0].page == 31
    assert validate(ovs, lambda s: SOURCE) == []
    assert validate(ovs, lambda s: SOURCE.replace("effect two", "effect 2")) != []


def test_missing_file(tmp_path):
    assert load_core_rules(tmp_path / "nope.md") == [] and core_overrides(tmp_path / "nope.md") == []


def test_entry_without_source_fails_validation(tmp_path):
    p = tmp_path / "core-rules.md"
    p.write_text("### MADE UP\nTiming: Any Hero Phase\nEffect: Lorem invented.\n")
    errs = validate(core_overrides(p), lambda s: (_ for _ in ()).throw(FileNotFoundError(s)))
    assert errs and "MADE UP" in errs[0] and "no Source" in errs[0]
