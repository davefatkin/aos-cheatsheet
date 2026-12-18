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
    assert c.ambiguous == set()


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
