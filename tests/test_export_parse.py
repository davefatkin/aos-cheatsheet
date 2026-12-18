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
