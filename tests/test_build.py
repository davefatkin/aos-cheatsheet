import warnings
from dataclasses import replace
from pathlib import Path

import pytest

from aoscs import build
from aoscs.build import BuildOptions
from aoscs.fit import FitResult
from aoscs.source_aosdata import DataUnavailable

LIST = """Test List 500/2000 pts

Testfaction
Test Formation
General's Handbook 2026-27
Drops: 1
Spell Lore - Lore of Tests
Manifestation Lore - Manifestations of Testing

Battle Tactic Cards: Test Card

General's Regiment
{unit} (200)
 • General
{extra}
Faction Terrain
{terrain}

Created with Warhammer Age of Sigmar: The App
App: 1.0 | Data: 1
"""


def make_list(unit="Test Hero", extra="", terrain="Test Wood", formation="Test Formation"):
    return LIST.format(unit=unit, extra=extra, terrain=terrain).replace("Test Formation", formation)


@pytest.fixture
def env(tmp_path, monkeypatch, fx_data):
    local = tmp_path / "local"
    local.mkdir()
    monkeypatch.setenv("AOSCS_LOCAL", str(local))
    monkeypatch.setenv("AOSCS_CACHE", str(tmp_path / "cache"))
    rendered = []

    def fake_fit(render, out_stem, columns=None):
        html = render(2, 7.5)
        rendered.append(html)
        Path(out_stem).parent.mkdir(parents=True, exist_ok=True)
        Path(out_stem).with_suffix(".pdf").write_bytes(b"%PDF-1.4 test")
        return FitResult(Path(out_stem).with_suffix(".pdf"), Path(out_stem).with_suffix(".html"), 2, 7.5, 2, False)

    def fetch(ref, cache, refresh=False):
        return fx_data

    def run(text, **opts):
        return build.run(text, BuildOptions(out_dir=tmp_path / "out", **opts), fetch=fetch, fit=fake_fit)

    return run, local, rendered


def test_ok_result_has_pdf_and_names(env):
    run, _, _ = env
    r = run(make_list())
    assert r.status == "ok"
    assert r.fitted.pages == 2 and r.fitted.pdf.exists()
    assert (r.name, r.faction) == ("Test List", "Testfaction")


def test_unmatched_lists_names(env):
    run, _, _ = env
    r = run(make_list("Test Heroo"))
    assert r.status == "unmatched"
    assert r.unmatched[0].name == "Test Heroo" and "Test Hero" in r.unmatched[0].candidates


def test_picks_fix_a_name_for_this_build(env):
    run, _, _ = env
    assert run(make_list("Test Heroo"), picks={"Test Heroo": "Test Hero"}).status == "ok"


def test_leave_off_drops_a_unit_and_its_enhancements(env):
    run, _, _ = env
    text = make_list(extra="Nonsense Unit (100)\n • Bogus Trait\n")
    assert run(text).status == "unmatched"
    assert run(text, leave_off=[("unit", "Nonsense Unit")]).status == "ok"


def test_leave_off_terrain_and_enhancement(env):
    run, _, _ = env
    text = make_list(extra="Test Hunters with Test Scythes (100)\n • Bogus Trait\n", terrain="Bogus Wood")
    r = run(text)
    assert r.status == "unmatched" and {u.name for u in r.unmatched} == {"Bogus Trait", "Bogus Wood"}
    assert run(text, leave_off=[("enhancement", "Bogus Trait"), ("terrain", "Bogus Wood")]).status == "ok"


def test_formation_and_lore_cannot_be_left_off(env):
    run, _, _ = env
    text = make_list(formation="Bogus Formation")
    r = run(text, leave_off=[("formation", "Bogus Formation")])
    assert r.status == "unmatched" and r.unmatched[0].kind == "formation"


def test_stale_picks_and_leave_offs_are_ignored(env):
    run, _, _ = env
    r = run(make_list(), picks={"Gone Unit": "Test Hero"}, leave_off=[("unit", "Gone Unit"), ("terrain", "Gone Wood")])
    assert r.status == "ok"
    assert not [w for w in r.warnings if "Gone" in w]


def test_no_faction(env):
    run, _, _ = env
    assert run("hello").status == "no_faction"


def test_no_data(env, tmp_path):
    def boom(ref, cache, refresh=False):
        raise DataUnavailable("x")

    r = build.run(make_list(), BuildOptions(out_dir=tmp_path / "out"), fetch=boom, fit=None)
    assert r.status == "no_data" and r.errors == ["x"]


def test_fell_back_records_cache_warning(env, tmp_path, fx_data):
    def fetch(ref, cache, refresh=False):
        warnings.warn("aos-data ref 'b' could not be downloaded (404); using cache")
        return fx_data

    _, _, _ = env
    r = build.run(make_list(), BuildOptions(out_dir=tmp_path / "out"), fetch=fetch,
                  fit=lambda render, stem, columns=None: FitResult(Path(stem).with_suffix(".pdf"),
                                                                   Path(stem).with_suffix(".html"), 2, 7.5, 2, False))
    assert r.fell_back and "using cache" in r.fell_back
    assert any("using cache" in n for n in r.notices)


def test_overrides_fail(env):
    run, local, _ = env
    (local / "overrides.toml").write_text(
        '[[override]]\ntarget = "unit:Test Hero"\nability = "Test Passive"\naction = "replace"\n'
        'effect = "Not in the source."\nsource = "deadbeef"\n')
    r = run(make_list())
    assert r.status == "overrides" and r.errors


def test_pasted_names_reach_the_sheet_escaped(env):
    run, _, rendered = env
    payload = '<script>alert(1)</script><iframe src="file:///etc/passwd">'
    r = run(make_list(unit=f"Test Hero with {payload}"), notes=payload)
    assert r.status == "ok", r.unmatched
    html = rendered[-1].split("</style>", 1)[1]
    assert "&lt;script&gt;" in html and "<script" not in html and "<iframe" not in html


def test_leave_off_says_what_it_left_off(env):
    run, _, _ = env
    text = make_list(extra="Nonsense Unit (100)\n")
    r = run(text, leave_off=[("unit", "Nonsense Unit"), ("unit", "Gone Unit")])
    assert r.status == "ok"
    assert "left off this sheet: Nonsense Unit" in r.notices
    assert not [n for n in r.notices if "Gone Unit" in n]


def test_override_messages_are_kept_apart(env):
    run, local, _ = env
    (local / "overrides.toml").write_text(
        '[[override]]\ntarget = "enhancement:Lorem Artefact"\nability = "Lorem Artefact"\naction = "replace"\n'
        'effect = "Lorem."\nsource = "manual"\n')
    r = run(make_list())
    assert r.status == "ok"
    assert r.override_notes and all(n.startswith("override ") for n in r.override_notes)
    assert all(n in r.warnings for n in r.override_notes)   # the CLI still prints them


def test_known_factions_are_the_ones_with_their_own_catalog():
    # "Otherfaction - Library.cat" alone, like the retired Orruk Warclans: shared units, nothing to build from
    from aoscs.build import known_factions
    known = known_factions(Path(__file__).parent / "fixtures/aosdata")
    assert known["Testfaction"] == {"Test Host"}
    assert "Otherfaction" not in known


def test_override_settles_two_texts_in_the_data(env, monkeypatch):
    run, local, rendered = env
    real = build.load_catalog

    def two_texts(*args):
        cat = real(*args)
        abilities = cat.enhancements["Test Relic"][1]
        cat.ambiguous = {"Test Relic": [[replace(abilities[0], effect="Lorem other text.")]]}
        return cat

    monkeypatch.setattr(build, "load_catalog", two_texts)
    text = make_list(extra=" • Test Relic")
    assert run(text).status == "unmatched"
    (local / "overrides.toml").write_text('''[[override]]
target = "enhancement:Test Relic"
ability = "Test Relic"
action = "replace"
effect = "Lorem settled text."
''')
    assert run(text).status == "ok"
    assert "Lorem settled text." in rendered[-1]
