from pathlib import Path

from aoscs.export_parse import parse_export

FX = Path(__file__).parent / "fixtures/lists"


def test_gw_app_export():
    s = parse_export((FX / "sample-gwapp.txt").read_text())
    assert (s.name, s.points, s.limit) == ("Swordfish II", 1980, 2000)
    assert (s.faction, s.formation, s.drops) == ("Sylvaneth", "Glade Defenders", 4)
    assert s.ghb == "General's Handbook 2026-27"
    assert s.spell_lore == "Lore of the Deepwood"
    assert s.prayer_lore == "Lore of the Spirit-Song"
    assert s.manifestation_lore == "Manifestations of the Deepwood"
    assert s.tactic_cards == ["Flanking Firestorm", "Burning for Vengeance"]
    wr = s.units[0]
    assert (wr.name, wr.points, wr.regiment, wr.general) == ("Warsong Revenant", 210, "General's Regiment", True)
    assert wr.enhancements == [("Seed of Rebirth", None), ("Realmroot Guide", None)]
    kh = s.units[1]
    assert (kh.name, kh.reinforced) == ("Kurnoth Hunters with Greatscythes", True)
    assert kh.enhancements == [("Aspect of Heartwood", 10)]
    assert [u.name for u in s.units] == [
        "Warsong Revenant", "Kurnoth Hunters with Greatscythes", "Spite-Revenants",
        "Belthanos, First Thorn of Kurnoth", "Kurnoth Hunters with Greatswords", "The Lady of Vines",
    ]
    assert [(r.name, r.points, r.members) for r in s.ror] == [("Gotrek Gurnisson", 270, ["Gotrek Gurnisson"])]
    assert s.faction_terrain == ["Awakened Wyldwood"]
    assert s.app == "gw" and "1.42.0" in s.app_version
    assert s.unparsed == []


def test_sigdex_export():
    s = parse_export((FX / "sample-sigdex.txt").read_text())
    assert (s.points, s.app) == (1960, "sigdex")
    assert s.tactic_cards == ["Burning for Vengeance", "Flanking Firestorm"]
    assert s.units[1].name == "Kurnoth Hunters with Kurnoth Scythes"
    assert s.units[1].enhancements == [("Aspect of Heartwood", 10)]
    assert s.faction_terrain == ["Awakened Wyldwood"]
    assert [r.name for r in s.ror] == ["Gotrek Gurnisson"]
    assert s.unparsed == []  # "Wounds: 109" is recognized and ignored


def test_crlf_nbsp_and_unknown_lines():
    raw = (FX / "sample-gwapp.txt").read_text().replace("\n", "\r\n").replace("Drops: 4", "Drops:\u00a04")
    raw = raw.replace("Glade Defenders\r\n", "Glade Defenders\r\nSome Future Header Line\r\n")
    s = parse_export(raw)
    assert s.drops == 4 and s.formation == "Glade Defenders"
    assert s.unparsed == ["Some Future Header Line"]


# --- final review fixes -------------------------------------------------------

def test_army_of_renown_line_and_formation_by_content():
    raw = (FX / "sample-gwapp.txt").read_text().replace("Sylvaneth\nGlade Defenders\n",
                                                        "Sylvaneth\nArmy of Renown - Lorem Host\nGlade Defenders\n")
    s = parse_export(raw)
    assert s.army_of_renown == "Lorem Host" and s.formation == "Glade Defenders" and s.unparsed == []


def test_missing_formation_line():
    s = parse_export((FX / "sample-gwapp.txt").read_text().replace("Glade Defenders\n", ""))
    assert s.formation is None and s.ghb == "General's Handbook 2026-27"


# --- real-world export shapes (synthetic names) -------------------------------------
KNOWN = {"Testfaction": {"Test Host"}, "Otherfaction": set()}


def test_old_gw_app_export_with_separators_and_pipe_header():
    s = parse_export((FX / "sample-gwapp-old.txt").read_text(), KNOWN)
    assert (s.name, s.points, s.limit, s.faction, s.formation) == ("Swordfish II", 2000, 2000, "Testfaction", "Test Formation")
    assert s.manifestation_lore == "Manifestations of Testing"         # "(20 Points)" stripped
    assert s.tactic_cards == ["Test Card", "Other Card"]                # "Tactics", joined by "and"
    assert s.units[0].enhancements == [] and s.units[0].wargear == ["Test Staff"]   # "1x" bullets are wargear
    assert s.units[1].name == "Scourge of Testing: Test Hunters with Test Scythes" and s.units[1].reinforced
    assert s.faction_terrain == ["Test Wood"]
    assert s.unparsed == []


def test_army_of_renown_from_pipe_line_and_points_on_own_line():
    s = parse_export((FX / "sample-gwapp-aor.txt").read_text(), KNOWN)
    assert (s.name, s.points, s.faction, s.army_of_renown, s.formation) == ("Bebop crew", 1990, "Testfaction", "Test Host", None)
    assert s.unparsed == []


def test_nameless_sigdex_export_with_slash_tactics_and_code_fence():
    s = parse_export((FX / "sample-sigdex-nameless.txt").read_text(), KNOWN)
    assert (s.name, s.points, s.faction, s.formation) == ("", 1970, "Testfaction", "Test Formation")
    assert s.tactic_cards == ["Test Card", "Other Card"] and s.unparsed == [] and s.app == "sigdex"


def test_army_of_renown_named_where_the_formation_goes():
    raw = (FX / "sample-sigdex-nameless.txt").read_text().replace("Test Formation\n", "Test Host\n")
    s = parse_export(raw, KNOWN)
    assert s.army_of_renown == "Test Host" and s.formation is None


def test_more_export_variants():
    raw = (FX / "sample-gwapp-old.txt").read_text()
    raw = raw.replace("• 1x Test Staff", "• 1 Test Staff\u200b\u2060")
    raw = raw.replace("Faction Terrain\nTest Wood (10 Points)", "Faction Terrain: Test Wood")
    raw = raw.replace("Drops: 3", "Drops: 3\nAuxiliaries: 1 (+0 Points)")
    raw = raw.replace("---\nRegiment 1", "---\nAuxiliary Units\nTest Hero (200)\n---\nRegiment 1")
    s = parse_export(raw, KNOWN)
    assert s.units[0].wargear == ["Test Staff"] and s.faction_terrain == ["Test Wood"]
    assert [u.regiment for u in s.units] == ["General's Regiment", "Auxiliary Units", "Regiment 1"]
    assert s.unparsed == []
