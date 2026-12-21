import pytest

from aoscs.model import ListSpec, RoREntry, UnitEntry
from aoscs.overrides import Override, apply
from aoscs.resolve import ResolveError, load_aliases, normalize, resolve
from aoscs.source_aosdata import load_catalog


@pytest.fixture
def cat(fx_data):
    return load_catalog(fx_data, "Testfaction")


def spec(units=(), enh=None, cards=(), ror=(), formation="Test Formation", spell_lore="Lore of Tests",
         manifestation_lore="Manifestations of Testing", terrain=("Test Wood",), app="gw"):
    enh = enh or {}
    us = [UnitEntry(n, 100, "General's Regiment", enhancements=[(e, None) for e in enh.get(n, [])]) for n in units]
    return ListSpec(name="L", points=1000, limit=2000, faction="Testfaction", formation=formation, ghb=None,
                    drops=1, spell_lore=spell_lore, prayer_lore=None, manifestation_lore=manifestation_lore,
                    tactic_cards=list(cards), units=us,
                    ror=[RoREntry(n, 100, list(m)) for n, m in ror], faction_terrain=list(terrain),
                    app=app, app_version="", unparsed=[])


def test_normalize():
    assert normalize("  Ylthari’s   Guardians ") == "ylthari's guardians"


def test_exact_alias_and_variant_exclusion(cat):
    army = resolve(spec(units=["Test Hero", "Hunters Alias"]), cat, {"hunters alias": "Test Hunters with Test Scythes"})
    assert army.units[1].warscroll.data_name == "Test Hunters with Test Scythes"  # not the Scourge variant


def test_scourge_prefix_finds_variant(cat):
    army = resolve(spec(units=["Scourge of Testing Test Hunters with Test Scythes"]), cat, {})
    assert army.units[0].warscroll.data_name == "Test Hunters with Test Scythes (Scourge of Testing)"


def test_unresolved_collects_all_with_candidates(cat):
    with pytest.raises(ResolveError) as e:
        resolve(spec(units=["Test Heroo", "Nonsense Unit"], enh={"Test Heroo": ["Bogus Trait"]}), cat, {})
    kinds = {(u.kind, u.name) for u in e.value.unresolved}
    assert kinds == {("unit", "Test Heroo"), ("unit", "Nonsense Unit"), ("enhancement", "Bogus Trait")}
    assert "Test Hero" in next(u for u in e.value.unresolved if u.name == "Test Heroo").candidates


def test_unresolved_formation_and_lore(cat):
    with pytest.raises(ResolveError) as e:
        resolve(spec(units=["Test Hero"], formation="Bad Formation", spell_lore="Bad Lore"), cat, {})
    assert {(u.kind, u.name) for u in e.value.unresolved} == {("formation", "Bad Formation"), ("lore", "Bad Lore")}


def test_missing_card_warns_and_ror_resolves(cat):
    army = resolve(spec(units=["Test Hero"], cards=["Nope Card", "Test Card"], ror=[("Test Slayer RoR", ["Test Slayer"])]), cat, {})
    assert any("Nope Card" in w for w in army.warnings)
    assert [c.name for c in army.tactic_cards] == ["Test Card"]
    assert any(u.warscroll.name == "Test Slayer" for u in army.units)


def test_duplicate_entries_collapse(cat):
    army = resolve(spec(units=["Test Hero", "Test Hero"]), cat, {})
    assert len(army.units) == 1 and army.units[0].count == 2


def test_army_parts(cat):
    army = resolve(spec(units=["Test Hero"], enh={"Test Hero": ["Test Aspect"]}), cat, {})
    assert army.enhancements[0][:2] == ("Test Hero", "Test Aspect")
    assert army.enhancements[0][2][0].label == "Test Hero"
    assert [a.name for a in army.formation] == ["Test Formation Ability"]
    assert [a.name for a in army.spells] == ["Test Bolt", "Summon Test Hive"]
    assert [m.name for m in army.manifestations] == ["Test Hive"]
    assert [t.name for t in army.terrain] == ["Test Wood"]
    assert {a.name for a in army.battle_traits} == {"Test Trait", "Test Army Passive"}
    assert cat.units["Test Hero"].abilities[0].label == "Test Hero"  # catalog not mutated


def test_load_aliases(tmp_path):
    p = tmp_path / "a.toml"
    p.write_text('[aliases]\n"Foo’s Bar" = "Real Name"\n')
    assert load_aliases(p) == {"foo's bar": "Real Name"}
    assert load_aliases(tmp_path / "missing.toml") == {}


# --- final review fixes -------------------------------------------------------

def test_universal_manifestation_lore_resolves(cat):
    army = resolve(spec(units=["Test Hero"], manifestation_lore="Universal Test Lore"), cat, {})
    assert [m.name for m in army.manifestations] == ["Universal Test Thing"]


def test_ror_abilities_in_army(cat):
    army = resolve(spec(units=["Test Hero"], ror=[("Test Slayer RoR", ["Test Slayer"])]), cat, {})
    assert [(a.name, a.label) for a in army.ror_abilities] == [("Lorem RoR Rule", "Test Slayer RoR")]


def test_ambiguous_enhancement_fails_only_when_used(fx_data):
    amb = load_catalog(fx_data, "Ambiguous")
    s = spec(units=[], formation=None, spell_lore=None, manifestation_lore=None, terrain=())
    s.faction = "Ambiguous"
    resolve(s, amb, {})  # unused: fine
    amb.units["Test Hero"] = load_catalog(fx_data, "Testfaction").units["Test Hero"]
    with pytest.raises(ResolveError) as e:
        resolve(spec(units=["Test Hero"], enh={"Test Hero": ["Twin Trait"]}, formation=None, spell_lore=None,
                     manifestation_lore=None, terrain=()), amb, {})
    assert e.value.unresolved[0].kind == "enhancement" and "ambiguous" in e.value.unresolved[0].candidates[0]


def twin_trait(fx_data, *ovs):
    """A list that takes Twin Trait, which the data has with two different texts."""
    amb = load_catalog(fx_data, "Ambiguous")
    amb.units["Test Hero"] = load_catalog(fx_data, "Testfaction").units["Test Hero"]
    return resolve(spec(units=["Test Hero"], enh={"Test Hero": ["Twin Trait"]}, formation=None, spell_lore=None,
                        manifestation_lore=None, terrain=()), amb, {}, list(ovs))


# the override settles it whichever copy the data lists first, and is never called a leftover
@pytest.mark.parametrize("effect", ["Lorem version one.", "Lorem version two.", "Lorem version three."])
def test_override_settles_ambiguous_enhancement(fx_data, effect):
    ov = Override("enhancement:Twin Trait", "replace", ability="Twin Trait", effect=effect)
    army, notes = apply(twin_trait(fx_data, ov), [ov])
    [(_, name, [ab])] = army.enhancements
    assert (name, ab.effect, ab.overridden) == ("Twin Trait", effect, True)
    assert not any("delete it" in n for n in notes)


@pytest.mark.parametrize("ov", [
    Override("enhancement:Twin Trait", "replace", ability="Twin Trait", keywords="Lorem"),   # texts still differ
    Override("enhancement:Twin Trait", "replace", ability="Other", effect="Lorem."),
    Override("enhancement:Soft Twin", "replace", ability="Twin Trait", effect="Lorem."),
    Override("unit:Twin Trait", "replace", ability="Twin Trait", effect="Lorem."),
])
def test_override_that_leaves_the_texts_different_does_not_settle(fx_data, ov):
    with pytest.raises(ResolveError) as e:
        twin_trait(fx_data, ov)
    assert "enhancement:Twin Trait" in e.value.unresolved[0].candidates[0]   # says what to override


def test_units_shown_by_export_name(cat):
    army = resolve(spec(units=["Hunters Alias"], enh={"Hunters Alias": ["Test Aspect"]}), cat,
                   {"hunters alias": "Test Hunters with Test Scythes"})
    ws = army.units[0].warscroll
    assert ws.name == "Hunters Alias" and ws.data_name == "Test Hunters with Test Scythes"
    assert {a.label for a in ws.abilities} == {"Hunters Alias"}
    assert army.enhancements[0][0] == "Hunters Alias"
    assert cat.units["Test Hunters with Test Scythes"].name == "Test Hunters with Test Scythes"


def test_regiment_of_renown_points_on_its_first_member(cat):
    s = spec(units=["Test Hero"], ror=[("Test Slayer RoR", ["Test Slayer"])])
    s.ror[0].points = 270
    slayer = next(u for u in resolve(s, cat, {}).units if u.warscroll.name == "Test Slayer")
    assert slayer.entry.points == 270 and slayer.entry.regiment == "Regiment of Renown: Test Slayer RoR"


def test_regiments_recorded_per_unit_including_duplicates(cat):
    s = spec(units=["Test Hero", "Test Hero"])
    s.units[0].regiment, s.units[0].general = "General's Regiment", True
    s.units[1].regiment = "Regiment 2"
    au = resolve(s, cat, {}).units[0]
    assert au.count == 2 and au.regiments == ["General's Regiment", "Regiment 2"] and au.entry.general


def test_name_variants_from_real_exports(cat):
    army = resolve(spec(units=["Scourge of Testing: Test Hunters with Test Scythes", "Test Hero with Lorem Loadout"]), cat, {})
    assert [u.warscroll.data_name for u in army.units] == ["Test Hunters with Test Scythes (Scourge of Testing)", "Test Hero"]


def test_short_name_before_comma(cat):
    import copy
    cat.units["Lorem Pust, the Prince of Ipsum"] = copy.deepcopy(cat.units["Test Hero"])
    cat.units["Lorem Pust, the Prince of Ipsum"].id = "pust"
    cat.units["Lorem Pust, the Prince of Ipsum"].name = "Lorem Pust, the Prince of Ipsum"
    army = resolve(spec(units=["Lorem Pust"]), cat, {})
    assert army.units[0].warscroll.data_name == "Lorem Pust, the Prince of Ipsum"


def test_unit_option_bullet_is_not_an_enhancement(cat):
    army = resolve(spec(units=["Test Hero"], enh={"Test Hero": ["Test Staff"]}), cat, {})   # a wargear option
    assert army.enhancements == [] and army.units[0].enhancements == []


def test_unit_knows_its_enhancements(cat):
    army = resolve(spec(units=["Test Hero"], enh={"Test Hero": ["Test Aspect"]}), cat, {})
    assert army.units[0].enhancements == ["Test Aspect"]


def test_army_of_renown_lore_naming_and_the_prefixed_manifestations(cat):
    cat.lores["Spell Lore: Test Host"] = cat.lores["Lore of Tests"]
    army = resolve(spec(units=["Test Hero"], spell_lore="Test Host Spell Lore"), cat, {})
    assert [a.name for a in army.spells][:1] == ["Test Bolt"]
    import copy
    hive = copy.deepcopy(cat.units["Test Hive"]); hive.name, hive.id = "The Test Hive", "the-hive"
    cat.units.pop("Test Hive"); cat.all_units.pop("Test Hive"); cat.all_units["The Test Hive"] = [hive]
    army = resolve(spec(units=["Test Hero"]), cat, {})
    assert [m.name for m in army.manifestations] == ["The Test Hive"] and not army.warnings


def test_scourge_prefix_with_an_alias(cat):
    army = resolve(spec(units=["Scourge of Testing: Hunters Alias"]), cat, {"hunters alias": "Test Hunters with Test Scythes"})
    assert army.units[0].warscroll.data_name == "Test Hunters with Test Scythes (Scourge of Testing)"


def test_each_copy_keeps_its_own_entry(cat):
    s = spec(units=["Test Hunters with Test Scythes", "Test Hunters with Test Scythes"])
    s.units[0].reinforced = True
    au = resolve(s, cat, {}).units[0]
    assert [e.reinforced for e in au.entries] == [True, False]
