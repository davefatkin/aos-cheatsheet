import io
import shutil
import tomllib

import pytest

from aoscs.gwpdf import (extract_columns, find_section, gw_names, ingest, match_profiles, order_blocks, parse_profiles,
                         points_warnings, source_text)
from aoscs.model import ListSpec, UnitEntry
from tests.conftest import FIXTURES, make_pdf

FX_PROFILES = FIXTURES / "pdftext/profiles-sample.txt"
needs_poppler = pytest.mark.skipif(shutil.which("pdftotext") is None, reason="poppler not installed")


def test_parse_profiles_handles_split_letters_and_wrapped_names():
    pts = parse_profiles(FX_PROFILES.read_text(), "Testfaction")
    assert pts == {
        "Alpha Test Hero": 660,
        "Plain Test Unit": 260,
        "The Test Lady": 260,
        "Kest Hunters with Test Bows": 170,
        "Test Hunters with Test Scythes": 200,
        "Scourge of Testing Test Ancient": 260,
        "Delta Test Mage": 140,                   # not "Delta Test Mage Echo Test Pair,"
        "Echo Test Pair, Lorem Warsages": 330,    # centered on its numbers: one line above, one below
        "Bravo Test Lord, Lorem of Ipsum": 270,   # the same, after a drop-cap letter on its own line
        "Golf Test King, Lord of Lorem": 440,     # drop-cap letter on the same line as the notes
        "Foxtrot Wraith": 130,                    # not "... LEGENDS UNITS"
        "Legend Test Stalkers": 100,              # nothing from the footnote or the battle formations
    }


def _spec(app, units):
    return ListSpec(name="L", points=0, limit=2000, faction="Testfaction", formation=None, ghb=None, drops=None,
                    spell_lore=None, prayer_lore=None, manifestation_lore=None, tactic_cards=[], units=units,
                    ror=[], faction_terrain=[], app=app, app_version="", unparsed=[])


def _unit(name, pts, reinforced=False, enh=()):
    return UnitEntry(name, pts, "R", reinforced=reinforced, enhancements=list(enh))


def _check(spec, prof, units, aliases=None):
    return points_warnings(spec, prof, match_profiles(spec, prof, units, aliases or {}))


def test_points_warnings_count_enhancements():
    prof = {"Test Hunters with Test Scythes": 200}
    units, aliases = ["Hunters Data Name"], {"test hunters with test scythes": "Hunters Data Name"}
    gw = _spec("gw", [_unit("Test Hunters with Test Scythes", 410, True, [("Test Aspect", 10)])])
    sd = _spec("sigdex", [_unit("Hunters Data Name", 410, True, [("Test Aspect", 10)])])
    assert _check(gw, prof, units, aliases) == []
    assert _check(sd, prof, units, aliases) == []
    bad = _spec("gw", [_unit("Test Hunters with Test Scythes", 390, True)])
    assert _check(bad, prof, units, aliases) == [
        "Test Hunters with Test Scythes: export 390 vs Battle Profiles 400 (2×200)"]
    missing = _spec("gw", [_unit("Nobody", 100)])
    assert _check(missing, prof, units, aliases) == ["Nobody: no Battle Profiles entry"]


def test_points_check_matches_names_the_way_the_list_does():
    units = ["Lorem Hunters", "Lorem Hunters (Scourge of Aqshy)", "Gelgo Ipsum, the Prince of Lorem", "Dolor Riders",
             "Hobgrot Testers"]
    prof = {"Lorem Hunters": 100, "Scourge of Aqshy Lorem Hunters": 120, "Gelgo Ipsum, the Prince of Lorem": 90,
            "Dolor Riders": 80, "Hobgrot Testers": 70}
    spec = _spec("gw", [_unit("Scourge of Aqshy: Lorem Hunters", 120),   # GW app
                        _unit("Lorem Hunters (Scourge of Aqshy)", 120),   # Sigdex
                        _unit("Gelgo Ipsum", 90),                         # short for the full title
                        _unit("Dolor Riders with Lorem Spears", 80),      # one profile for every weapon
                        _unit("Hobgrotz Testers", 70)])                   # app spelling, data spelling in the PDF
    assert _check(spec, prof, units, {"hobgrotz testers": "Hobgrot Testers"}) == []


def test_find_section():
    text = "BATTLETOME: OTHERFACTION\nx\nBATTLETOME: TESTFACTION\nmine\nBATTLETOME: THIRD\ny"
    assert find_section(text, "Testfaction", ["Otherfaction", "Testfaction", "Third"]).strip().endswith("mine")
    assert find_section("T E S T F A C T I O N\nmine", "Testfaction", ["Testfaction"]).strip().endswith("mine")
    assert find_section("no header here", "Testfaction", ["Testfaction"]) == ""


def test_gw_names_swap_data_names_for_battle_profiles_names():
    prof = {"Test Hunters with Test Scythes": 200, "The Test Lady": 260, "Scourge of Aqshy Lorem Hunters": 120,
            "Dolor Riders": 80}
    units = ["Hunters Data Name", "The Test Lady", "Lorem Hunters (Scourge of Aqshy)", "Dolor Riders"]
    spec = _spec("sigdex", [_unit("Hunters Data Name", 400), _unit("the test lady", 260),
                            _unit("Lorem Hunters (Scourge of Aqshy)", 120), _unit("Dolor Riders with Lorem Spears", 80),
                            _unit("Nobody", 100)])
    gw_names(spec, match_profiles(spec, prof, units, {"test hunters with test scythes": "Hunters Data Name"}))
    assert [u.name for u in spec.units] == ["Test Hunters with Test Scythes", "The Test Lady",
                                            "Scourge of Aqshy Lorem Hunters", "Dolor Riders with Lorem Spears", "Nobody"]


def test_order_blocks_columns_bands_and_centered_headings():
    W = 600
    blocks = [  # (xMin, yMin, xMax, yMax, lines)
        (200, 10, 400, 20, ["CENTERED HEADING"]),
        (320, 30, 560, 40, ["right 1"]),
        (40, 30, 280, 40, ["left 1"]),
        (40, 50, 280, 60, ["left 2"]),
        (320, 50, 560, 60, ["right 2"]),
        (40, 80, 560, 90, ["full width"]),
        (40, 100, 280, 110, ["left 3"]),
        (320, 95, 560, 105, ["right 3"]),
    ]
    assert [b[4][0] for b in order_blocks(blocks, W)] == [
        "CENTERED HEADING", "left 1", "left 2", "right 1", "right 2", "full width", "left 3", "right 3"]


@needs_poppler
def test_extract_columns_on_real_pdf(tmp_path):
    items = [(200, 40, "CENTERED HEADING OVER BOTH")]
    items += [(40, 80 + i * 14, f"leftline{i} lorem") for i in range(4)]
    items += [(330, 80 + i * 14, f"rightline{i} ipsum") for i in range(4)]
    pdf = tmp_path / "t.pdf"
    pdf.write_bytes(make_pdf(items))
    text = extract_columns(pdf)
    order = [l.split()[0] for l in text.splitlines() if l.strip()]
    assert order[0] == "CENTERED"
    assert order[1:] == [f"leftline{i}" for i in range(4)] + [f"rightline{i}" for i in range(4)]


@needs_poppler
def test_ingest_idempotent(tmp_path, tiny_pdf_bytes):
    def op(*a, **k):
        return io.BytesIO(tiny_pdf_bytes)
    sp = tmp_path / "sources.toml"
    s1 = ingest("https://x/a.pdf", "tactic", None, tmp_path, sp, opener=op)
    s2 = ingest("https://x/a.pdf", "tactic", None, tmp_path, sp, opener=op)
    assert s1.id == s2.id and len(s1.id) == 8
    assert sp.read_text().count("[[source]]") == 1
    data = tomllib.loads(sp.read_text())
    assert data["source"][0]["type"] == "tactic" and data["source"][0]["url"] == "https://x/a.pdf"
    assert s1.title == "a"  # no PDF title -> URL file name
    assert "hello" in source_text(s1.id, tmp_path)
