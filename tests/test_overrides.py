import pytest

from aoscs.overrides import Override, apply, canon, load_overrides, validate
from aoscs.resolve import resolve
from aoscs.source_aosdata import load_catalog
from tests.test_resolve import spec


@pytest.fixture
def army(fx_data):
    cat = load_catalog(fx_data, "Testfaction")
    return resolve(spec(units=["Test Hero"], enh={"Test Hero": ["Test Aspect"]}, cards=["Test Card"]), cat, {})


def test_canon_keeps_hyphens_and_minus_signs():
    assert canon("Re-roll **^^Sylvaneth^^** ‘x’ •  y") == canon("re-roll SYLVANETH 'x' y")
    assert canon("Rend \u22121") == canon("Rend -1") != canon("Rend 1")     # true minus sign counts as hyphen


def test_validator_accepts_verbatim_across_linebreak_and_hyphen():
    src = "X Effect: Lorem ipsum dolor re-\nroll sit amet for this unit."
    ov = Override(target="unit:Test Hero", ability="X", action="replace",
                  effect="Lorem ipsum dolor re-roll sit amet for this unit.", source="s1")
    assert validate([ov], lambda s: src) == []


def test_validator_rejects_single_word_change():
    src = "X Effect: Lorem ipsum dolor sit amet for this unit."
    ov = Override(target="unit:Test Hero", ability="X", action="replace",
                  effect="Lorem ipsum dolor sat amet for this unit.", source="s1")
    errs = validate([ov], lambda s: src)
    assert len(errs) == 1 and "unit:Test Hero" in errs[0] and "effect" in errs[0]


def test_validator_checks_tiers():
    ov = Override(target="tactic:New Card", action="add", source="s1",
                  tiers=[["Affray: One", "Lorem affray text."]])
    assert validate([ov], lambda s: "AFFRAY: ONE Lorem affray text.") == []
    assert validate([ov], lambda s: "AFFRAY: ONE Lorem other text.") != []


def test_manual_skips_validation_and_apply_marks(army):
    ov = Override(target="unit:Test Hero", ability="Test Passive", action="replace", effect="New text.", source="manual")
    assert validate([ov], lambda s: "") == []
    a2, warns = apply(army, [ov])
    ab = next(a for a in a2.units[0].warscroll.abilities if a.name == "Test Passive")
    assert ab.effect == "New text." and ab.overridden and ab.origin == "manual"
    assert all("hand-typed" in w for w in warns)


def test_redundant_and_unknown_target_warn(army):
    same = next(a for a in army.units[0].warscroll.abilities if a.timing.passive)
    ovs = [Override(target="unit:Test Hero", ability=same.name, action="replace", effect=same.effect, source="manual"),
           Override(target="unit:Nobody", ability="Y", action="remove", source="manual")]
    _, warns = apply(army, ovs)
    assert any("matches data" in w for w in warns) and any("unit:Nobody" in w for w in warns)


def test_add_remove_stats_file_under_and_cite(army):
    ovs = [
        Override(target="unit:Test Hero", ability="Brand New", action="add", timing="Your Hero Phase",
                 effect="Lorem new.", source="a1b2c3d4", page=2),
        Override(target="unit:Test Hero", ability="Any Combat Ability", action="remove", source="manual"),
        Override(target="unit:Test Hero", action="stats", stats={"health": "8"}, source="manual", check=True),
        Override(target="enhancement:Test Aspect", ability="Test Aspect", action="file_under",
                 phases=["combat:any"], source="manual"),
        Override(target="tactic:Test Card", action="replace", card="Lorem new card intro.", source="manual"),
    ]
    a2, warns = apply(army, ovs)
    ws = a2.units[0].warscroll
    new = next(a for a in ws.abilities if a.name == "Brand New")
    assert new.timing.phases == ("hero",) and new.cite == "a1b2c3d4 p2" and new.origin == "pdf"
    assert "Any Combat Ability" not in {a.name for a in ws.abilities}
    assert ws.health == "8"
    assert any("please check them" in w for w in warns)
    asp = a2.enhancements[0][2][0]
    assert asp.extra_phases == ["combat:any"]
    assert a2.tactic_cards[0].card == "Lorem new card intro."


def test_load_overrides(tmp_path):
    p = tmp_path / "o.toml"
    p.write_text('[[override]]\ntarget = "unit:A"\nability = "B"\naction = "replace"\neffect = "E"\nsource = "manual"\n'
                 '[[override]]\ntarget = "unit:A"\naction = "stats"\nstats = { move = "6\\"" }\nsource = "manual"\n')
    ovs = load_overrides(p)
    assert [o.action for o in ovs] == ["replace", "stats"] and ovs[1].stats == {"move": '6"'}
    assert load_overrides(tmp_path / "missing.toml") == []


def test_override_targets_data_name_or_export_name(fx_data):
    cat = load_catalog(fx_data, "Testfaction")
    army = resolve(spec(units=["Hunters Alias"]), cat, {"hunters alias": "Test Hunters with Test Scythes"})
    for target in ("unit:Hunters Alias", "unit:Test Hunters with Test Scythes"):
        a2, warns = apply(army, [Override(target=target, action="stats", stats={"health": "9"}, source="manual")])
        assert a2.units[0].warscroll.health == "9" and all("hand-typed" in w for w in warns)



def test_validator_tells_minus_one_from_one():
    ov = Override(target="unit:Test Hero", ability="X", action="replace", effect="Lorem rend 1 ipsum.", source="s1")
    assert validate([ov], lambda s: "X Effect: Lorem rend -1 ipsum.") != []


def test_validator_joins_words_split_across_lines():
    ov = Override(target="unit:Test Hero", ability="X", action="replace", effect="Lorem lamentiri ipsum.", source="s1")
    assert validate([ov], lambda s: "X Effect: Lorem lamen-\ntiri ipsum.") == []


def test_validator_checks_ability_name_and_keywords():
    ov = Override(target="unit:Test Hero", ability="Lorem Strike", action="add", effect="Lorem effect.",
                  keywords="**^^Spell^^**, **^^Unlimited^^**", source="s1")
    assert validate([ov], lambda s: "LOREM STRIKE Effect: Lorem effect. Keywords: Spell, Unlimited") == []
    errs = validate([ov], lambda s: "LOREM SMITE Effect: Lorem effect. Keywords: Spell")
    assert any("ability name" in e for e in errs) and any("keyword" in e and "Unlimited" in e for e in errs)


def test_used_by_is_applied_and_counts_for_redundancy(army):
    ov = Override(target="unit:Test Hero", ability="Test Command", action="replace", used_by="Lorem user.", source="manual")
    a2, _ = apply(army, [ov])
    assert next(a for a in a2.units[0].warscroll.abilities if a.name == "Test Command").used_by == "Lorem user."
    same = next(a for a in a2.units[0].warscroll.abilities if a.name == "Test Command")
    _, warns = apply(a2, [Override(target="unit:Test Hero", ability="Test Command", action="replace",
                                   used_by=same.used_by, source="manual")])
    assert any("matches data" in w for w in warns)


def test_hand_typed_overrides_are_flagged(army):
    ov = Override(target="unit:Test Hero", ability="Test Passive", action="replace", effect="New text.", source="manual")
    _, warns = apply(army, [ov])
    assert any("hand-typed" in w for w in warns)
