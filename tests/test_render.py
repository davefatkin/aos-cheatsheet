from aoscs.model import Ability, ArmyUnit, Block, Entry, Section, Sheet, TacticCard, UnitEntry, Warscroll, Weapon
from aoscs.render import render_html
from aoscs.timing import parse_timing


def ab(name="Lorem Ability", effect="Lorem effect.", **kw):
    return Ability(name=name, label="Test Unit", timing=parse_timing(kw.pop("timing", "Your Hero Phase")), effect=effect, **kw)


def ws(name="Test Unit", kind="unit", weapons=None, models_min=1, **kw):
    base = dict(id=name, name=name, kind=kind, move='6"', health="5", save="4+", control="2", ward=None,
                banishment=None, keywords=["INFANTRY", "WARD (6+)"], weapons=weapons or [], abilities=[],
                models_min=models_min, cost=None)
    base.update(kw)
    return Warscroll(**base)


def sheet(sections=(), warscrolls=(), cards=(), notes=None):
    return Sheet(header={"name": "Lorem List", "faction": "Testfaction", "formation": "Test Formation",
                         "points": "1980/2000", "drops": "4", "app": "GW app 1.42.0"},
                 sections=list(sections), warscrolls=list(warscrolls), tactic_cards=list(cards), notes=notes,
                 footer="aos-data @abc1234 (2026-12-14)")


def sheet_with_effect(text):
    return sheet([Section("hero", "Hero Phase", [Block("Your turn", [Entry("TEST UNIT", ab(effect=text), "CV 7")])])])


def test_escapes_and_inches():
    html = render_html(sheet_with_effect('Within ½" & <3 models, ‘quoted’ **bold** ^^sylvaneth^^'), 2, 7)
    assert 'Within ½" &amp; &lt;3 models, ‘quoted’ <b>bold</b> <span class="kw">SYLVANETH</span>' in html


def test_entry_parts():
    a = ab(declare="Lorem declare.", used_by="Lorem user.")
    html = render_html(sheet([Section("hero", "Hero Phase", [Block("Your turn", [Entry("TEST UNIT", a, "1/turn")])])]), 2, 7)
    assert "TEST UNIT - Lorem Ability" in html and "1/turn" in html
    assert "Declare:" in html and "Effect:" in html and "Used By:" in html
    assert html.index("Declare:") < html.index("Effect:")


def test_reinforced_size_and_no_empty_weapon_table():
    melee = Weapon("Lorem Blade", "melee", "", "3", "3+", "3+", "1", "2", "Anti-charge (+1 Rend)")
    unit = ArmyUnit(UnitEntry("Test Unit", 400, "R", reinforced=True), ws(weapons=[melee], models_min=3))
    manif = ws(name="Test Hive", kind="manifestation", control=None, banishment="8+", keywords=["MANIFESTATION"])
    html = render_html(sheet(warscrolls=[unit, manif]), 2, 7)
    assert "6 models" in html and "400 pts" in html
    assert html.count('<table class="weapons"') == 1
    assert "Banish" in html and "8+" in html
    assert "Anti-charge (+1 Rend)" in html


def test_duplicate_count_shown():
    unit = ArmyUnit(UnitEntry("Test Unit", 100, "R"), ws(), count=2)
    assert "×2" in render_html(sheet(warscrolls=[unit]), 2, 7)


def test_override_marker_and_columns():
    a = ab(overridden=True, cite="a1b2c3d4 p2")
    html = render_html(sheet([Section("hero", "Hero Phase", [Block("Your turn", [Entry("TEST UNIT", a)])])]), 3, 6.5)
    assert "†" in html and "columns: 3" in html and "6.5pt" in html


def test_header_cards_notes_footer():
    card = TacticCard("Lorem Card", "Lorem intro.", [("Affray: One", "Lorem one."), ("Strike: Two", "Lorem two.")])
    html = render_html(sheet(cards=[card], notes="Remember the **thing** & stuff"), 2, 7)
    for s in ("Lorem List", "Testfaction", "Test Formation", "1980/2000", "Drops 4", "Lorem Card", "Affray: One",
              "Lorem two.", "Notes", "Remember the <b>thing</b> &amp; stuff", "aos-data @abc1234"):
        assert s in html, s
    assert html.startswith("<!DOCTYPE html>") and "@page" in html and "Letter" in html


def test_font_stack_avoids_emoji_fallback():
    # On WSL fontconfig maps "Arial" to Noto Color Emoji (digits render as emoji glyphs).
    html = render_html(sheet(), 2, 7)
    stack = html.split("font:", 1)[1].split(";", 1)[0]
    assert stack.index("Nimbus Sans") < stack.index("Arial")


def test_blank_lines_collapse_and_no_duplicate_subheading():
    s = sheet([Section("always", "Always On", [Block("Always on", [Entry("X", ab(effect="one\n\n\ntwo"))])])])
    html = render_html(s, 2, 7)
    assert "one<br>two" in html
    assert "<h3>" not in html


def test_nothing_below_six_point_floor():
    import re
    html = render_html(sheet(), 3, 6)
    css = html.split("<style>", 1)[1].split("</style>", 1)[0]
    assert not re.search(r"font-size:\s*[\d.]+em", css), "em-relative sizes can drop below 6pt"
    sizes = [float(x) for x in re.findall(r"font(?:-size)?:\s*([\d.]+)pt", css)]
    assert sizes and min(sizes) >= 6


def test_badge_does_not_change_line_height_and_table_rows_have_room():
    css = render_html(sheet(), 2, 7).split("<style>", 1)[1].split("</style>", 1)[0]
    badge = css.split(".badge {", 1)[1].split("}", 1)[0]
    assert "display: inline;" in badge and "white-space: nowrap" in badge and "border:" not in badge
    assert "background:" in badge  # shaded inline badge: never changes line spacing, never splits
    cell = css.split("table.weapons th, table.weapons td {", 1)[1].split("}", 1)[0]
    pad = cell.split("padding:", 1)[1].split(";", 1)[0].split()
    assert float(pad[0].rstrip("pt")) >= 0.5  # text clear of the rule above


def test_single_asterisks_are_italics_not_literal():
    html = render_html(sheet_with_effect("*Lorem note*: ipsum. **Bold** stays, 2 * 3 stays."), 2, 7)
    assert "<i>Lorem note</i>: ipsum. <b>Bold</b> stays, 2 * 3 stays." in html


def test_bold_italic_opener_nests_correctly():
    html = render_html(sheet_with_effect("***Lorem Note**: ipsum dolor.*"), 2, 7)
    assert "<i><b>Lorem Note</b>: ipsum dolor.</i>" in html


def test_section_headers_trim_to_caps_with_even_padding():
    css = render_html(sheet(), 2, 7).split("<style>", 1)[1].split("</style>", 1)[0]
    h2 = css.split("h2 {", 1)[1].split("}", 1)[0]
    assert "text-box: trim-both cap alphabetic" in h2
    pad = h2.split("padding:", 1)[1].split(";", 1)[0].split()
    assert pad[0] == pad[2] if len(pad) == 4 else len(pad) <= 2  # same space above and below


def test_regiment_points_labelled():
    unit = ArmyUnit(UnitEntry("Test Slayer", 270, "Regiment of Renown: Lorem"), ws(name="Test Slayer"))
    assert "270 pts (regiment)" in render_html(sheet(warscrolls=[unit]), 2, 7)


def test_subheadings_keep_descenders_inside():
    css = render_html(sheet(), 2, 7).split("<style>", 1)[1].split("</style>", 1)[0]
    h3 = css.split("h3 {", 1)[1].split("}", 1)[0]
    assert "text-box: trim-both cap text" in h3  # trim to the descender, not the baseline


def test_warscroll_uses_gw_labels():
    melee = Weapon("Lorem Blade", "melee", "", "3", "3+", "3+", "1", "2", "")
    ranged = Weapon("Lorem Bow", "ranged", '18"', "2", "4+", "3+", "1", "1", "")
    unit = ArmyUnit(UnitEntry("Test Unit", 100, "R"), ws(weapons=[melee, ranged], ward="6+"))
    manif = ws(name="Test Hive", kind="manifestation", control=None, banishment="8+")
    html = render_html(sheet(warscrolls=[unit, manif]), 2, 7)
    for label in ("<b>Move</b>", "<b>Health</b>", "<b>Save</b>", "<b>Control</b>", "<b>Ward</b>", "<b>Banishment</b>"):
        assert label in html, label
    for short in ("<b>M</b>", "<b>H</b>", "<b>Sv</b>", "<b>Ctrl</b>", "<b>Banish</b>", "<th>A</th>"):
        assert short not in html, short
    assert "<th>Weapon</th><th>Rng</th><th>Atk</th><th>Hit</th><th>Wnd</th><th>Rnd</th><th>Dmg</th>" in html
    assert html.index("Lorem Bow") < html.index("Lorem Blade")   # ranged first, as on GW warscrolls


def test_stat_line_wraps_instead_of_overflowing():
    css = render_html(sheet(), 3, 6).split("<style>", 1)[1].split("</style>", 1)[0]
    assert "flex-wrap: wrap" in css.split(".stats {", 1)[1].split("}", 1)[0]


def test_warscroll_shows_regiment_and_general():
    gen = ArmyUnit(UnitEntry("Test Unit", 210, "General's Regiment", general=True), ws(), regiments=["General's Regiment"])
    two = ArmyUnit(UnitEntry("Other Unit", 100, "Regiment 1"), ws(name="Other Unit"), count=2,
                   regiments=["Regiment 1", "Regiment 2"])
    ror = ArmyUnit(UnitEntry("Slayer", 270, "Regiment of Renown: Lorem"), ws(name="Slayer"),
                   regiments=["Regiment of Renown: Lorem"])
    html = render_html(sheet(warscrolls=[gen, two, ror, ws(name="Test Hive", kind="manifestation")]), 2, 7)
    assert '<div class="regiment">General\'s Regiment · General</div>' in html
    assert '<div class="regiment">Regiment 1, Regiment 2</div>' in html
    assert '<div class="regiment">Regiment of Renown</div>' in html
    assert html.count('class="regiment"') == 3    # manifestations and terrain aren't in a regiment



def test_pdf_and_hand_typed_overrides_have_different_marks():
    pdf = ab(name="From Pdf", overridden=True, origin="pdf", cite="a1b2c3d4 p2")
    hand = ab(name="By Hand", overridden=True, origin="manual")
    html = render_html(sheet([Section("hero", "Hero Phase", [Block("Your turn", [Entry("T", pdf), Entry("T", hand)])])]), 2, 7)
    assert html.count("†") == 1 and html.count("‡") == 1


def test_copies_with_different_setups_are_each_shown():
    au = ArmyUnit(UnitEntry("Test Unit", 410, "R", reinforced=True), ws(models_min=3), count=2,
                  regiments=["R", "R"], entries=[UnitEntry("Test Unit", 410, "R", reinforced=True),
                                                 UnitEntry("Test Unit", 200, "R")])
    same = ArmyUnit(UnitEntry("Other", 100, "R"), ws(name="Other", models_min=5), count=2, regiments=["R", "R"],
                    entries=[UnitEntry("Other", 100, "R"), UnitEntry("Other", 100, "R")])
    html = render_html(sheet(warscrolls=[au, same]), 2, 7)
    assert "6 models · 410 pts + 3 models · 200 pts" in html
    assert "5 models · 100 pts · ×2" in html


def test_warscroll_names_its_enhancements():
    gen = ArmyUnit(UnitEntry("Test Unit", 210, "General's Regiment", general=True), ws(),
                   regiments=["General's Regiment"], enhancements=["Lorem Artefact", "Ipsum Trait"])
    plain = ArmyUnit(UnitEntry("Other Unit", 100, "Regiment 1"), ws("Other Unit"), regiments=["Regiment 1"],
                     enhancements=["Dolor Aspect"])
    html = render_html(sheet(warscrolls=[gen, plain]), 2, 7)
    assert '<div class="regiment">General\'s Regiment · General · Lorem Artefact, Ipsum Trait</div>' in html
    assert '<div class="regiment">Regiment 1 · Dolor Aspect</div>' in html


PAYLOAD = ('"><script>alert(1)</script><img src=x onerror=alert(1)><iframe src="file:///etc/passwd"></iframe>'
           '<link rel=stylesheet href=//evil><style>@import url(//evil)</style>')


def test_sheet_has_csp_first_in_head():
    from aoscs.render import CSP
    html = render_html(sheet(), 2, 7)
    assert html.startswith('<!DOCTYPE html><html><head><meta charset="utf-8">'
                           f'<meta http-equiv="Content-Security-Policy" content="{CSP}">')
    assert "default-src 'none'" in CSP and "script-src" not in CSP


def test_hostile_text_is_inert():
    a = ab(name=PAYLOAD, effect=PAYLOAD, declare=PAYLOAD)
    unit = ArmyUnit(UnitEntry(PAYLOAD, 100, "Regiment 1"), ws(name=PAYLOAD, keywords=[PAYLOAD], abilities=[a]),
                    regiments=["Regiment 1"], enhancements=[PAYLOAD])
    s = sheet([Section("hero", "Hero Phase", [Block("Your turn", [Entry(PAYLOAD, a, "1/turn")])])], [unit],
              notes=PAYLOAD)
    s.header["name"] = PAYLOAD
    html = render_html(s, 2, 7)
    body = html.split("</style>", 1)[1]   # everything after the template's own style block
    for bad in ("<script", "<img", "<iframe", "<link", "<style"):
        assert bad not in body, bad
    assert "&lt;script&gt;" in body


def test_title_attribute_escapes_quotes():
    a = ab(name="Cited", overridden=True, origin="pdf", cite='x" onmouseover="y')
    html = render_html(sheet([Section("hero", "Hero Phase", [Block("Your turn", [Entry("T", a)])])]), 2, 7)
    assert 'title="x&quot; onmouseover=&quot;y"' in html
