import pytest

from aoscs.layout import Options, build_sheet, merge_label
from aoscs.model import Ability
from aoscs.resolve import resolve
from aoscs.source_aosdata import load_catalog
from aoscs.timing import parse_timing
from tests.test_resolve import spec


@pytest.fixture
def cat(fx_data):
    return load_catalog(fx_data, "Testfaction")


@pytest.fixture
def army(cat):
    return resolve(spec(units=["Test Hero", "Test Hunters with Test Scythes"],
                        enh={"Test Hunters with Test Scythes": ["Test Reacting Aspect"]}, cards=["Test Card"]), cat, {})


@pytest.fixture
def sheet(army):
    return build_sheet(army, [], Options(), "footer")


def sec(sheet, key):
    return next(s for s in sheet.sections if s.key == key)


def has(sheet, key):
    return any(s.key == key for s in sheet.sections)


def block(section, title):
    return next(b for b in section.blocks if b.title == title)


def names(section, title):
    return {e.ability.name for b in section.blocks if b.title == title for e in b.entries}


def all_names(sheet):
    return {e.ability.name for s in sheet.sections for b in s.blocks for e in b.entries}


def core_ability():
    return Ability(name="Lorem Core", label="Core · 1 CP", timing=parse_timing("Any Combat Phase"), origin="core")


def test_any_side_listed_once_under_any_turn(sheet):
    combat = sec(sheet, "combat")
    assert "Any Combat Ability" in names(combat, "Any turn")
    assert "Any Combat Ability" not in names(combat, "Your turn") | names(combat, "Enemy turn")
    assert "Test Command" in names(combat, "Enemy turn") and "Test Command" not in names(combat, "Any turn")
    assert [b.title for b in combat.blocks] == ["Any turn", "Enemy turn"]


def test_reaction_filed_beside_referenced_ability(sheet):
    assert "Test Reacting Aspect" in names(sec(sheet, "end_turn"), "Your turn")  # refs 'Test Trait' (End of Your Turn)
    assert not has(sheet, "reactions")


def test_unit_passives_only_in_warscroll(sheet):
    assert "Test Passive" not in all_names(sheet)
    assert "Test Army Passive" in names(sec(sheet, "always"), "Always on")


def test_merge_label():
    assert merge_label(["Kurnoth Hunters with Kurnoth Scythes", "Kurnoth Hunters with Kurnoth Greatswords"]) == \
        "KURNOTH HUNTERS (KURNOTH SCYTHES / KURNOTH GREATSWORDS)"
    assert merge_label(["Alpha", "Beta"]) == "ALPHA / BETA"
    assert merge_label(["Solo Unit"]) == "SOLO UNIT"


def test_identical_abilities_merged(cat):
    hunters = cat.units["Test Hunters with Test Scythes"]
    import copy
    twin = copy.deepcopy(hunters)
    twin.id, twin.name = "u-twin", "Test Hunters with Test Swords"
    for a in twin.abilities:
        a.label = twin.name
    cat.units[twin.name] = twin
    army = resolve(spec(units=["Test Hunters with Test Scythes", "Test Hunters with Test Swords"]), cat, {})
    sh = build_sheet(army, [], Options(), "")
    entries = [e for b in sec(sh, "combat").blocks if b.title == "Any turn" for e in b.entries
               if e.ability.name == "Shared Thicket"]
    assert len(entries) == 1
    assert entries[0].label == "TEST HUNTERS WITH (TEST SCYTHES / TEST SWORDS)" or \
        entries[0].label == "TEST HUNTERS (TEST SCYTHES / TEST SWORDS)"


def test_duplicate_unit_printed_once(cat):
    army = resolve(spec(units=["Test Hero", "Test Hero"]), cat, {})
    sh = build_sheet(army, [], Options(), "")
    units = [w for w in sh.warscrolls if getattr(w, "count", None)]
    assert len(units) == 1 and units[0].count == 2
    spells = [e for e in block(sec(sh, "hero"), "Spells & Prayers").entries if e.ability.name == "Test Spell"]
    assert len(spells) == 1


def test_toggles(army):
    sh = build_sheet(army, [core_ability()], Options(core=False, tactics=False, warscrolls=False), "")
    assert not any(e.label.startswith("Core") for s in sh.sections for b in s.blocks for e in b.entries)
    assert sh.tactic_cards == [] and sh.warscrolls == []
    sh2 = build_sheet(army, [core_ability()], Options(), "")
    assert "Lorem Core" in names(sec(sh2, "combat"), "Any turn")
    assert [c.name for c in sh2.tactic_cards] == ["Test Card"]


def test_spell_badge_and_casters(sheet):
    entries = block(sec(sheet, "hero"), "Spells & Prayers").entries
    own = next(e for e in entries if e.ability.name == "Test Spell")
    assert own.badge == "CV 7" and "TEST HERO" in own.label
    lore = next(e for e in entries if e.ability.name == "Test Bolt")
    assert "LORE OF TESTS" in lore.label and "TEST HERO" in lore.label


def test_frequency_badge_and_extra_phases(army):
    army.enhancements[0][2][0].extra_phases = ["combat:any"]
    sh = build_sheet(army, [], Options(), "")
    assert "Test Reacting Aspect" in names(sec(sh, "combat"), "Any turn")
    hero_any = block(sec(sh, "hero"), "Any turn").entries
    form = next(e for e in hero_any if e.ability.name == "Test Formation Ability")
    assert form.badge == "1/turn (army)"


def test_unknown_timing_goes_to_other_with_warning(army):
    army.battle_traits.append(Ability(name="Weird", label="Battle Trait", timing=parse_timing("When the moon is full")))
    sh = build_sheet(army, [], Options(), "")
    assert "Weird" in names(sec(sh, "other"), "Other")
    assert any("Weird" in w for w in sh.warnings)


def test_header(sheet):
    assert sheet.header["name"] == "L" and sheet.header["points"] == "1000/2000"


def test_command_cost_badge(sheet):
    cmd = next(e for e in block(sec(sheet, "combat"), "Enemy turn").entries if e.ability.name == "Test Command")
    assert cmd.badge == "1 CP"


def test_ror_abilities_on_sheet(cat):
    army = resolve(spec(units=["Test Hero"], ror=[("Test Slayer RoR", ["Test Slayer"])]), cat, {})
    sh = build_sheet(army, [], Options(), "")
    e = next(e for e in block(sec(sh, "hero"), "Your turn").entries if e.ability.name == "Lorem RoR Rule")
    assert e.label == "TEST SLAYER ROR"


def test_core_keyword_rules_follow_the_core_setting(army):
    def passives(sh):
        return {a.name for w in sh.warscrolls for a in getattr(w, "warscroll", w).abilities}
    assert "Champion" in passives(build_sheet(army, [], Options(core=True), ""))
    assert "Champion" not in passives(build_sheet(army, [], Options(core=False), ""))
    assert "Test Passive" in passives(build_sheet(army, [], Options(core=False), ""))


def test_header_app_version_is_tidy(army):
    from aoscs.layout import app_label
    assert app_label("gw", "App: 1.42.0 | Data: 514") == "GW app 1.42.0, data 514"
    assert app_label("sigdex", "App Version: 26.1.1 | Server Version: 4.2.4 | Data Version: v38") == "Sigdex 26.1.1, data v38"
    assert app_label("gw", "") == "GW app"


def test_prayer_badge_is_just_the_value(cat):
    from aoscs.layout import _badge
    a = Ability(name="P", label="L", timing=parse_timing("Your Hero Phase"), chanting_value="4")
    assert _badge(a) == "CV 4"
