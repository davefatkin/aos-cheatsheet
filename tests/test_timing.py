import pytest

from aoscs.timing import parse_timing

CASES = [
    ("Your Hero Phase", ("hero",), "your", None),
    ("Enemy Hero Phase", ("hero",), "enemy", None),
    ("Any Combat Phase", ("combat",), "any", None),
    ("Enemy Combat Phase", ("combat",), "enemy", None),
    ("Once Per Turn (Army), Any Combat Phase", ("combat",), "any", "Once Per Turn (Army)"),
    ("Once Per Battle, Your Movement Phase", ("movement",), "your", "Once Per Battle"),
    ("Deployment Phase", ("deployment",), "any", None),
    ("Once Per Battle (Army), Deployment Phase", ("deployment",), "any", "Once Per Battle (Army)"),
    ("Start of Battle Round", ("start_round",), "any", None),
    ("Start of Any Turn", ("start_turn",), "any", None),
    ("End of Your Turn", ("end_turn",), "your", None),
    ("End of Any Turn", ("end_turn",), "any", None),
    ("Reaction: You declared a Fight ability for this unit", ("combat",), "any", None),
    ("Reaction: You declared an Attack ability", ("shooting", "combat"), "any", None),
    ("Reaction: Opponent declared a Charge ability", ("charge",), "any", None),
    ("Reaction: Opponent declared a ^^**Spell**^^ ability for a unit within 30\" of this unit", ("hero",), "enemy", None),
    ("Once Per Turn (Army), Reaction: You made an unmodified chanting roll of 1", ("hero",), "your", "Once Per Turn (Army)"),
    # typos seen in aos-data on 2026-12-18
    ("Once Per Turn (Army). End of Any Turn", ("end_turn",), "any", "Once Per Turn (Army)"),
    ("Once Per battle, Enemy Hero Phase", ("hero",), "enemy", "Once Per Battle"),
    ("Once Per Battle Round, Start of Battle Round", ("start_round",), "any", "Once Per Battle Round"),
    ("Once Per\u00a0 Battle, Any Hero Phase", ("hero",), "any", "Once Per Battle"),
    ("Once Per Turn (Army) Your Movement Phase", ("movement",), "your", "Once Per Turn (Army)"),
]


@pytest.mark.parametrize("raw,phases,side,freq", CASES)
def test_parse(raw, phases, side, freq):
    t = parse_timing(raw)
    assert (t.phases, t.side, t.frequency) == (phases, side, freq)


def test_reaction_text_and_ref_ability():
    t = parse_timing("Once Per Battle, Reaction: You declared the 'Endless Growth' ability")
    assert t.phases == () and t.ref_ability == "Endless Growth" and t.frequency == "Once Per Battle"
    assert parse_timing("Reaction: Opponent declared a ^^**Spell**^^ ability").reaction == "Opponent declared a Spell ability"


def test_passive_and_unknown():
    assert parse_timing("Passive").passive and parse_timing(None).passive
    t = parse_timing("When the moon is full")
    assert t.unknown and t.phases == () and not t.passive
