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


# real aos-data variants (checked across all factions, 2026-12-18)
VARIANTS = [
    ("Once Per Turn (Army), Any HeroPhase", ("hero",), "any", "Once Per Turn (Army)"),
    ("Once Per Turn(Army), Any Combat Phase", ("combat",), "any", "Once Per Turn (Army)"),
    ("Once Per Battle(Army), Any Shooting Phase", ("shooting",), "any", "Once Per Battle (Army)"),
    ("Once Per Turn (Army,) Your Shooting Phase", ("shooting",), "your", "Once Per Turn (Army)"),
    ("One Per Turn (Army), Any Combat Phase", ("combat",), "any", "Once Per Turn (Army)"),
    ("Onec Per Turn (Army), Any Combat Phase", ("combat",), "any", "Once Per Turn (Army)"),
    ("Start of First Battle Round", ("start_round",), "any", None),
    ("Once Per Battle (Army), Start of First Battle Round", ("start_round",), "any", "Once Per Battle (Army)"),
    ("End of Final Battle Round", ("end_turn",), "any", None),
    ("Once Per Phase (Army), Reaction: You declared a **^^Move^^** ability for this unit", ("movement",), "any", "Once Per Phase (Army)"),
    ("Your Shooting Phase, Reaction: You declared a **^^Shoot^^** ability for this unit.", ("shooting",), "your", None),
    ("Once Per Turn (Army), Any Combat Phase, Reaction: You declared a **^^Fight^^** ability for this unit", ("combat",), "any", "Once Per Turn (Army)"),
    ("You declared a **^^Fight^^** ability for this unit", ("combat",), "any", None),
    ("Reaction: Opponent declared the 'Rally' command for a unit within 12\" of this unit", ("hero",), "any", None),
    ("Reaction: You declared the 'Redeploy' command for a friendly unit", ("movement",), "any", None),
    ("Reaction: Opponent declared the 'All-out Defence' command for a unit within 6\"", ("shooting", "combat"), "any", None),
]


@pytest.mark.parametrize("raw,phases,side,freq", VARIANTS)
def test_real_data_variants(raw, phases, side, freq):
    t = parse_timing(raw)
    assert (t.phases, t.side, t.frequency, t.unknown) == (phases, side, freq, False)


def test_once_per_phase_badge():
    from aoscs.layout import _freq_badge
    assert _freq_badge("Once Per Phase (Army)") == "1/phase (army)"
