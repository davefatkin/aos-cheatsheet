import io
import json
import tarfile

import pytest

from aoscs.source_aosdata import CatalogError, DataUnavailable, fetch, load_catalog


def test_load_catalog_units_and_profiles(fx_data):
    c = load_catalog(fx_data, "Testfaction")
    h = c.units["Test Hero"]
    assert (h.move, h.health, h.save, h.control, h.ward) == ('6"', "7", "5+", "2", "6+")
    assert "WIZARD (1)" in h.keywords
    spell = next(a for a in h.abilities if a.casting_value)
    assert spell.casting_value == "7" and spell.timing.phases == ("hero",)
    assert any(a.timing.passive for a in h.abilities)
    cmd = next(a for a in h.abilities if a.name == "Test Command")
    assert cmd.command_cost == "1" and cmd.timing.side == "enemy"
    hunters = c.units["Test Hunters with Test Scythes"]
    assert hunters.models_min == 3 and hunters.weapons[0].kind == "melee"
    assert hunters.weapons[0].abilities == "Anti-charge (+1 Rend)"
    assert c.units["Test Hive"].kind == "manifestation" and c.units["Test Wood"].kind == "terrain"
    assert c.units["Test Hive"].banishment == "8+" and c.units["Test Hive"].control is None


def test_groups_cards_and_ror(fx_data):
    c = load_catalog(fx_data, "Testfaction")
    assert c.enhancements["Test Aspect"][0] == "Aspects of the Deepwoods"
    assert c.enhancements["Test Relic"][0] == "Artefacts of Power"
    assert "Test Scar" not in c.enhancements  # Path to Glory groups excluded
    assert "Test Formation" in c.formations and c.battle_traits
    assert [a.name for a in c.lores["Lore of Tests"]] == ["Test Bolt"]
    assert c.lores["Lore of Tests"][0].casting_value == "6"
    assert [a.name for a in c.lores["Manifestations of Testing"]] == ["Summon Test Hive"]
    card = c.tactic_cards["Test Card"]
    assert [t[0] for t in card.tiers] == ["Affray: Lorem One", "Strike: Lorem Two", "Domination: Lorem Three"]
    assert card.tiers[0][1] == "Lorem affray condition."
    assert c.all_units["Test Slayer"][0].health == "8"
    assert c.all_units["Universal Test Thing"][0].kind == "manifestation"


def test_duplicate_enhancement_dedup_and_ambiguous(fx_data):
    c = load_catalog(fx_data, "Testfaction")
    assert c.enhancements["Test Relic"][1][0].effect == "Lorem relic effect."
    assert len(c.enhancements["Test Relic"][1]) == 1
    assert c.ambiguous == {}


def _tarball(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"aos-data-main/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_fetch_downloads_and_records_meta(tmp_path):
    tgz = _tarball({"A.gst": "<g/>", "B.cat": "<c/>", "README.md": "x", "sub/C.cat": "<c/>"})
    commit = json.dumps({"sha": "abc1234def", "commit": {"committer": {"date": "2026-12-14T01:19:38Z"}}}).encode()

    def opener(url, timeout=None):
        return io.BytesIO(commit if "api.github.com" in url else tgz)

    d = fetch("main", tmp_path, opener=opener)
    assert sorted(p.name for p in d.iterdir()) == ["A.gst", "B.cat", "meta.json"]
    meta = json.loads((d / "meta.json").read_text())
    assert (meta["ref"], meta["sha"], meta["date"]) == ("main", "abc1234def", "2026-12-14")


def test_fetch_falls_back_to_cache_and_errors_clearly(tmp_path):
    def boom(*a, **k):
        raise OSError("offline")

    with pytest.raises(DataUnavailable, match="ref 'nope'"):
        fetch("nope", tmp_path, opener=boom)
    cached = tmp_path / "aos-data" / "main"
    cached.mkdir(parents=True)
    (cached / "meta.json").write_text('{"ref":"main","sha":"abc","date":"2026-12-14","fetched":"2000-01-01"}')
    with pytest.warns(UserWarning, match="cache"):
        assert fetch("main", tmp_path, opener=boom) == cached


# --- final review fixes -------------------------------------------------------

def test_linked_abilities_followed_and_core_keyword_rules_marked(fx_data):
    abil = {a.name: a for a in load_catalog(fx_data, "Testfaction").units["Test Hunters with Test Scythes"].abilities}
    assert abil["Lorem Chamber"].origin == "data"   # shared rule from a faction library
    assert abil["Champion"].origin == "core"        # keyword rule from the game system


def test_model_count_sums_model_types(fx_data):
    assert load_catalog(fx_data, "Testfaction").units["Test Mixed Unit"].models_min == 10


def test_unit_linked_from_own_faction_but_defined_elsewhere(fx_data):
    assert "Shared Legend" in load_catalog(fx_data, "Testfaction").units


def test_universal_lores_available(fx_data):
    c = load_catalog(fx_data, "Testfaction")
    assert [a.name for a in c.lores["Universal Test Lore"]] == ["Summon Universal Test Thing"]


def test_ror_abilities_loaded(fx_data):
    c = load_catalog(fx_data, "Testfaction")
    assert [a.name for a in c.ror_abilities["Test Slayer RoR"]] == ["Lorem RoR Rule"]


def test_ambiguity_is_lazy_and_canon_equal_texts_are_not_ambiguous(fx_data):
    c = load_catalog(fx_data, "Ambiguous")  # no longer raises at load
    assert "Soft Twin" in c.enhancements and "Twin Trait" in c.ambiguous


def test_missing_faction_raises_catalog_error(fx_data):
    with pytest.raises(CatalogError, match="no catalog for faction 'Nope'"):
        load_catalog(fx_data, "Nope")


def test_fetch_uses_a_short_timeout(tmp_path):
    seen = []

    def opener(url, timeout=None):
        seen.append(timeout)
        raise OSError("offline")

    with pytest.raises(DataUnavailable):
        fetch("main", tmp_path, opener=opener)
    assert seen and max(seen) <= 30


def test_truncated_download_keeps_the_existing_cache(tmp_path):
    cached = tmp_path / "aos-data" / "main"
    cached.mkdir(parents=True)
    (cached / "Good.cat").write_text("<c/>")
    (cached / "meta.json").write_text('{"ref":"main","sha":"abc","date":"2026-12-14","fetched":"2000-01-01"}')
    good = _tarball({"A.gst": "<g/>"})

    def opener(url, timeout=None):
        return io.BytesIO(b"{}" if "api.github.com" in url else good[: len(good) // 2])   # cut off mid-download

    with pytest.warns(UserWarning, match="cache"):
        assert fetch("main", tmp_path, opener=opener) == cached
    assert (cached / "Good.cat").exists() and not (cached / "A.gst").exists()


HANDBOOKS = """<gameSystem id="gs" name="Seasons" xmlns="http://www.battlescribe.net/schema/gameSystemSchema">
  <forceEntries>
    <forceEntry id="hb27" name="✦ General's Handbook 2026-27"/>
    <forceEntry id="hb26" name="General's Handbook 2025-26"/>
    <forceEntry id="ptg" name="Path to Glory"/>
  </forceEntries>
</gameSystem>"""


def _entry(name, text, shown=""):
    return (f'<selectionEntry id="{name}{text}" name="{name}" type="upgrade" hidden="{"true" if shown else "false"}">{shown}'
            f'<profiles><profile id="{name}{text}p" name="{name}" typeName="Ability (Passive)"><characteristics>'
            f'<characteristic name="Effect">Lorem {text}.</characteristic></characteristics></profile></profiles></selectionEntry>')


def _shown_for(*ids):
    """What aos-data puts on something hidden, to show it in these kinds of game."""
    conditions = "".join(f'<condition type="instanceOf" value="1" field="selections" scope="ancestor" childId="{i}"/>' for i in ids)
    return ('<modifiers><modifier type="set" value="false" field="hidden"><conditionGroups><conditionGroup type="or">'
            f'<conditions>{conditions}</conditions></conditionGroup></conditionGroups></modifier></modifiers>')


def _table(name, shown, *entries):
    return (f'<selectionEntryGroup id="{name}" name="{name}" hidden="{"true" if shown else "false"}">{shown}'
            f'<selectionEntries>{"".join(entries)}</selectionEntries></selectionEntryGroup>')


@pytest.fixture
def seasons(tmp_path):
    old, new = _shown_for("ptg", "hb26"), _shown_for("ptg", "hb27")
    tables = (_table("Old Table", old, _entry("Carried Over", "old"), _entry("Old Only", "old"))
              + _table("New Table", new, _entry("Carried Over", "new"), _entry("New Only", "new"))
              + _table("Always", "", _entry("Always There", "always"), _entry("Old Entry", "old", old))
              + _table("Campaign", _shown_for("ptg"), _entry("Campaign Item", "campaign")))
    (tmp_path / "Seasons.gst").write_text(HANDBOOKS)
    (tmp_path / "Seasonal.cat").write_text(
        '<catalogue id="sea" name="Seasonal" xmlns="http://www.battlescribe.net/schema/catalogueSchema"><sharedSelectionEntryGroups>'
        f'<selectionEntryGroup id="art" name="Artefacts of Power"><selectionEntryGroups>{tables}</selectionEntryGroups></selectionEntryGroup>'
        + _table("Battle Formations: Seasonal", "", _entry("Old Formation", "old", old), _entry("New Formation", "new", new))
        + _table("Spell Lores", "", *(
            f'<selectionEntry id="l{n}" name="{n}" type="upgrade"><entryLinks><entryLink id="k{n}" name="{n}" '
            f'type="selectionEntryGroup" targetId="{t}"/></entryLinks></selectionEntry>'
            for n, t in (("Old Lore", "g1"), ("New Lore", "g2"), ("Same Lore", "g3"))))
        + '</sharedSelectionEntryGroups></catalogue>')

    def lore(id_, name, shown, spell):
        return (f'<selectionEntryGroup id="{id_}" name="{name}" hidden="true">{shown}<selectionEntries>'
                f'<selectionEntry id="{id_}s" name="{spell}" type="upgrade"><profiles><profile id="{id_}p" name="{spell}" '
                'typeName="Ability (Spell)"><characteristics><characteristic name="Casting Value">6</characteristic>'
                '</characteristics></profile></profiles></selectionEntry></selectionEntries></selectionEntryGroup>')

    (tmp_path / "Lores.cat").write_text(
        '<catalogue id="lor" name="Lores" xmlns="http://www.battlescribe.net/schema/catalogueSchema"><sharedSelectionEntryGroups>'
        + lore("g1", "Old Lore", old, "Old Spell") + lore("g2", "New Lore", new, "New Spell")
        + lore("g3", "Same Lore", old, "Same Old Spell") + lore("g4", "Same Lore", new, "Same New Spell")
        + '</sharedSelectionEntryGroups></catalogue>')
    return tmp_path


@pytest.mark.parametrize("handbook, text, gone, formation", [
    ("General's Handbook 2026-27", "new", {"Old Only", "Old Entry"}, "New Formation"),
    ("✦ General's Handbook 2025-26", "old", {"New Only"}, "Old Formation"),
    (None, "new", {"Old Only", "Old Entry"}, "New Formation"),                           # no handbook named: the newest
    ("General's Handbook 2031-32", "new", {"Old Only", "Old Entry"}, "New Formation"),   # one the data doesn't have
])
def test_only_the_lists_season_is_read(seasons, handbook, text, gone, formation):
    c = load_catalog(seasons, "Seasonal", handbook=handbook)
    assert c.ambiguous == {}
    assert c.enhancements["Carried Over"][1][0].effect == f"Lorem {text}."
    every = {"Carried Over", "Old Only", "New Only", "Always There", "Old Entry", "Campaign Item"}
    assert set(c.enhancements) == every - gone   # tables that aren't tied to a season are left alone
    assert set(c.formations) == {formation}


@pytest.mark.parametrize("handbook, expected", [
    ("General's Handbook 2026-27", {"New Lore": ["New Spell"], "Same Lore": ["Same New Spell"]}),
    ("General's Handbook 2025-26", {"Old Lore": ["Old Spell"], "Same Lore": ["Same Old Spell"]}),
])
def test_another_seasons_lore_is_left_out_not_left_empty(seasons, handbook, expected):
    c = load_catalog(seasons, "Seasonal", handbook=handbook)
    assert {name: [a.name for a in spells] for name, spells in c.lores.items()} == expected


def test_without_handbooks_in_the_data_nothing_is_skipped(seasons):
    (seasons / "Seasons.gst").unlink()
    assert {"Old Only", "New Only"} <= set(load_catalog(seasons, "Seasonal").enhancements)
