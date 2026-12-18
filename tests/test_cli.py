import json
import subprocess
import urllib.error
from pathlib import Path

import pytest

import aoscs.cli as cli
from aoscs.fit import FitResult

FX_LISTS = Path(__file__).parent / "fixtures" / "lists"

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

Faction Terrain
Test Wood

Created with Warhammer Age of Sigmar: The App
App: 1.0 | Data: 1
"""


@pytest.fixture
def env(tmp_path, monkeypatch, fx_data):
    local = tmp_path / "local"
    local.mkdir()
    monkeypatch.setenv("AOSCS_LOCAL", str(local))
    monkeypatch.setenv("AOSCS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(cli, "fetch", lambda ref, cache, refresh=False: fx_data)
    calls = []

    def fake_fit(render, out_stem, columns=None):
        html = render(2, 7.5)
        Path(out_stem).parent.mkdir(parents=True, exist_ok=True)
        Path(out_stem).with_suffix(".html").write_text(html)
        calls.append(html)
        return FitResult(Path(out_stem).with_suffix(".pdf"), Path(out_stem).with_suffix(".html"), 2, 7.5, 2, False)

    monkeypatch.setattr(cli, "fit", fake_fit)
    return tmp_path, local, calls


def _list(tmp_path, unit="Test Hero"):
    p = tmp_path / "list.txt"
    p.write_text(LIST.format(unit=unit))
    return p


def test_build_ok(env, capsys):
    tmp, local, calls = env
    assert cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")]) == 0
    assert len(calls) == 1 and "Test Spell" in calls[0] and "Lorem card intro" in calls[0]
    out = capsys.readouterr().out
    assert "test-list.pdf" in out and "2 columns" in out


def test_build_unresolved_exit_6_json(env, capsys):
    tmp, _, _ = env
    assert cli.main(["build", str(_list(tmp, "Nonsense Unit")), "--out", str(tmp / "out")]) == 6
    data = json.loads(capsys.readouterr().out)
    assert data[0]["kind"] == "unit" and data[0]["name"] == "Nonsense Unit"


def test_build_bad_override_exit_3(env, capsys):
    tmp, local, _ = env
    (local / "overrides.toml").write_text(
        '[[override]]\ntarget = "unit:Test Hero"\nability = "Test Passive"\naction = "replace"\n'
        'effect = "Not in the source."\nsource = "deadbeef"\n')
    assert cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")]) == 3
    assert "not ingested" in capsys.readouterr().out
    assert cli.main(["check-overrides"]) == 3


def test_toggles_and_notes(env):
    tmp, _, calls = env
    notes = tmp / "notes.md"
    notes.write_text("Lorem my note")
    cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out"), "--no-tactics", "--no-warscrolls",
              "--notes", str(notes)])
    assert "Lorem card intro" not in calls[-1] and "Warscrolls" not in calls[-1] and "Lorem my note" in calls[-1]


def test_data_unavailable_exit_4(env, monkeypatch):
    tmp, _, _ = env

    def boom(*a, **k):
        raise cli.DataUnavailable("aos-data ref 'x' could not be downloaded")

    monkeypatch.setattr(cli, "fetch", boom)
    assert cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")]) == 4


def test_catalog_error_exit_5_and_unparsed_warned_on_every_path(env, capsys):
    tmp, _, _ = env
    p = tmp / "bad.txt"
    p.write_text(LIST.format(unit="Test Hero").replace("Testfaction", "Nofaction"))
    assert cli.main(["build", str(p), "--out", str(tmp / "out")]) == 5
    assert "no catalog for faction" in capsys.readouterr().out
    p.write_text("Here's my list:\n" + LIST.format(unit="Test Hero"))   # stray chatter is warned, not fatal
    assert cli.main(["build", str(p), "--out", str(tmp / "out")]) == 0
    assert "unrecognized export line: Here's my list:" in capsys.readouterr().out
    p.write_text(LIST.format(unit="Nonsense Unit").replace("Test Formation\n", "Test Formation\nMystery Line\n"))
    assert cli.main(["build", str(p), "--out", str(tmp / "out")]) == 6
    out = capsys.readouterr().out
    assert "unrecognized export line: Mystery Line" in out


def test_windows_path_only_under_wsl(env, capsys, monkeypatch):
    tmp, _, _ = env
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")])
    assert "wsl$" not in capsys.readouterr().out
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")])
    assert "\\\\wsl$\\Ubuntu\\" in capsys.readouterr().out


def test_out_dir_from_env(env, monkeypatch, capsys):
    tmp, _, calls = env
    monkeypatch.setenv("AOSCS_OUT", str(tmp / "envout"))
    assert cli.main(["build", str(_list(tmp))]) == 0
    assert str(tmp / "envout" / "test-list.pdf") in capsys.readouterr().out


def test_local_aliases_merged_with_bundled(env):
    tmp, local, _ = env
    (local / "aliases.toml").write_text('[aliases]\n"hero alias" = "Test Hero"\n')
    assert cli.main(["build", str(_list(tmp, "Hero Alias")), "--out", str(tmp / "out")]) == 0


def test_core_rules_warning_names_real_path(env, capsys):
    tmp, local, _ = env
    cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")])
    assert f"no {local / 'core-rules.md'}" in capsys.readouterr().out


def test_bad_option_is_usage_error_2(env):
    with pytest.raises(SystemExit) as e:
        cli.main(["build", "--no-such-option"])
    assert e.value.code == 2


@pytest.mark.parametrize("exc,needle", [
    (cli.ToolMissing("no headless Chromium found; set CHROME_BIN"), "Chromium"),
    (FileNotFoundError(2, "No such file or directory", "pdfinfo"), "pdfinfo"),
    (subprocess.CalledProcessError(1, ["chrome-headless-shell", "--print-to-pdf"]), "chrome-headless-shell"),
])
def test_tool_problems_exit_7_with_message(env, monkeypatch, capsys, exc, needle):
    tmp, _, _ = env

    def broken_fit(*a, **k):
        raise exc

    monkeypatch.setattr(cli, "fit", broken_fit)
    assert cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")]) == 7
    out = capsys.readouterr().out
    assert out.startswith("error:") and needle in out and "Traceback" not in out


def test_ingest_download_failure_exit_4(env, monkeypatch, capsys):
    def broken_ingest(*a, **k):
        raise urllib.error.HTTPError("https://x/a.pdf", 404, "Not Found", None, None)

    monkeypatch.setattr(cli, "ingest", broken_ingest)
    assert cli.main(["ingest", "https://x/a.pdf", "--type", "tactic"]) == 4
    assert "could not download" in capsys.readouterr().out


def test_config_turns_sections_off(env):
    tmp, local, calls = env
    (local / "config.toml").write_text("tactics = false\nwarscrolls = false\n")
    assert cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")]) == 0
    assert "Lorem card intro" not in calls[-1] and "Warscrolls" not in calls[-1]
    assert "Test Spell" in calls[-1]


def test_config_core_false_silences_missing_core_warning(env, capsys):
    tmp, local, _ = env
    (local / "config.toml").write_text("core = false\n")
    cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")])
    assert "core rules are left off" not in capsys.readouterr().out


def test_long_list_names_make_short_file_names():
    long = "The Everqueen's Wrath of the Deepwood Glades Marching Forth to Reclaim Ghyran From Every Last Servant"
    slug = cli._slug(long)
    assert len(slug) <= 60 and slug.startswith("the-everqueen-s-wrath") and not slug.endswith("-")
    assert len(cli._slug("Lorem" + "ipsum" * 25)) <= 60
    assert cli._slug("Swordfish II") == "swordfish-ii"


def test_footer_is_short():
    from types import SimpleNamespace
    cat = SimpleNamespace(ref="main", sha="abcdef1234", date="2026-12-14")
    src = [SimpleNamespace(title="a-very-long-gw-file-name-" * 3, fetched="2026-12-18")] * 6
    f = cli._footer(cat, src)
    assert f.startswith("aos-data main @abcdef1 (2026-12-14) · 6 GW PDFs") and "a-very-long" not in f
    assert len(f) < 90


def test_build_reads_old_app_and_army_of_renown_exports(env, fx_data):
    tmp, _, calls = env
    for name in ("sample-gwapp-old.txt", "sample-gwapp-aor.txt"):
        src = FX_LISTS / name
        assert cli.main(["build", str(src), "--out", str(tmp / "out")]) == 0, name
    assert "Test Hero" in calls[-1]


def test_build_recognises_army_of_renown_in_the_formation_slot(env):
    tmp, _, _ = env
    p = tmp / "aor.txt"
    p.write_text((FX_LISTS / "sample-sigdex-nameless.txt").read_text().replace("Test Formation\n", "Test Host\n"))
    assert cli.main(["build", str(p), "--out", str(tmp / "out")]) == 0


def test_cache_fallback_warning_is_printed(env, monkeypatch, capsys, fx_data):
    import warnings
    tmp, _, _ = env

    def fallback(ref, cache, refresh=False):
        warnings.warn("aos-data ref 'main' could not be downloaded (offline); using cache")
        return fx_data

    monkeypatch.setattr(cli, "fetch", fallback)
    assert cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out")]) == 0
    assert "warning: aos-data ref 'main' could not be downloaded (offline); using cache" in capsys.readouterr().out


def test_overflow_message_names_the_columns_used(env, monkeypatch, capsys):
    tmp, _, _ = env
    monkeypatch.setattr(cli, "fit", lambda render, out_stem, columns=None: FitResult(
        Path(out_stem).with_suffix(".pdf"), Path(out_stem).with_suffix(".html"), 2, 6.0, 3, True))
    cli.main(["build", str(_list(tmp)), "--out", str(tmp / "out"), "--columns", "2"])
    out = capsys.readouterr().out
    assert "even at 6pt / 2 columns" in out and "3 columns" not in out


def test_no_warscrolls_help_mentions_passives(capsys):
    with pytest.raises(SystemExit):
        cli.main(["build", "--help"])
    assert "passive" in capsys.readouterr().out


# --- several PDFs -------------------------------------------------------------

def _fake_ingest(calls, fail=()):
    from aoscs.gwpdf import Source

    def ingest(url, type, faction, cache, sources_path, known_factions=None):
        if url in fail:
            raise urllib.error.URLError("offline")
        calls.append((type, url, faction))
        return Source(id=f"id{len(calls)}", url=url, type=type, faction=faction or "", title=url.rsplit("/", 1)[-1],
                      sha256="x", fetched="2026-12-18")
    return ingest


def test_ingest_from_a_list_file(env, monkeypatch, capsys):
    tmp, _, _ = env
    calls = []
    monkeypatch.setattr(cli, "ingest", _fake_ingest(calls))
    f = tmp / "pdfs.txt"
    f.write_text("# my PDFs\n\ncore      https://x/core.pdf\n"
                 "errata    https://x/errata.pdf   Maggotkin of Nurgle\nprofiles  https://x/profiles.pdf\n")
    assert cli.main(["ingest", "--from", str(f)]) == 0
    assert calls == [("core", "https://x/core.pdf", None), ("errata", "https://x/errata.pdf", "Maggotkin of Nurgle"),
                     ("profiles", "https://x/profiles.pdf", None)]
    assert capsys.readouterr().out.count("source id:") == 3


def test_ingest_list_file_rejects_a_bad_line(env, monkeypatch, capsys):
    tmp, _, _ = env
    monkeypatch.setattr(cli, "ingest", _fake_ingest([]))
    f = tmp / "pdfs.txt"
    f.write_text("core https://x/core.pdf\nbattlescroll https://x/b.pdf\n")
    assert cli.main(["ingest", "--from", str(f)]) == 2
    assert "line 2" in capsys.readouterr().out


def test_ingest_list_file_keeps_going_after_a_failed_download(env, monkeypatch, capsys):
    tmp, _, _ = env
    calls = []
    monkeypatch.setattr(cli, "ingest", _fake_ingest(calls, fail={"https://x/bad.pdf"}))
    f = tmp / "pdfs.txt"
    f.write_text("core https://x/bad.pdf\ntactic https://x/card.pdf\n")
    assert cli.main(["ingest", "--from", str(f)]) == 4
    assert calls == [("tactic", "https://x/card.pdf", None)]
    assert "could not download https://x/bad.pdf" in capsys.readouterr().out


def test_ingest_needs_a_url_and_type_or_a_list_file(env):
    with pytest.raises(SystemExit) as e:
        cli.main(["ingest", "https://x/a.pdf"])          # no --type
    assert e.value.code == 2


def test_sources_lists_ids_usage_and_which_profiles_count(env, capsys):
    tmp, local, _ = env
    (local / "sources.toml").write_text(
        '[[source]]\nid = "old11111"\nurl = "u1"\ntype = "profiles"\nfaction = ""\ntitle = "profiles-november"\nsha256 = "a"\nfetched = "2026-11-02"\n\n'
        '[[source]]\nid = "err22222"\nurl = "u2"\ntype = "errata"\nfaction = "Testfaction"\ntitle = "rules-updates"\nsha256 = "b"\nfetched = "2026-12-10"\n\n'
        '[[source]]\nid = "new33333"\nurl = "u3"\ntype = "profiles"\nfaction = ""\ntitle = "profiles-december"\nsha256 = "c"\nfetched = "2026-12-12"\n')
    (local / "overrides.toml").write_text(
        '[[override]]\ntarget = "unit:A"\nability = "B"\naction = "remove"\nsource = "err22222"\n\n'
        '[[override]]\ntarget = "unit:C"\nability = "D"\naction = "remove"\nsource = "err22222"\n')
    assert cli.main(["sources"]) == 0
    out = capsys.readouterr().out
    lines = {l.split()[0]: l for l in out.splitlines() if l[:8] in ("old11111", "err22222", "new33333")}
    assert "2 overrides" in lines["err22222"]
    assert "points check" in lines["new33333"] and "replaced by new33333" in lines["old11111"]


def test_sources_counts_core_rules_and_names_untitled_pdfs(env, capsys):
    tmp, local, _ = env
    (local / "sources.toml").write_text(
        '[[source]]\nid = "core1234"\nurl = "https://x/eng_core_rules.pdf"\ntype = "core"\nfaction = ""\n'
        'title = "core1234"\nsha256 = "a"\nfetched = "2026-12-18"\n')
    (local / "core-rules.md").write_text("### LOREM\nTiming: Any Hero Phase\nEffect: Lorem.\nSource: core1234 p1\n")
    assert cli.main(["sources"]) == 0
    line = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("core1234"))
    assert "1 core rule" in line and "override" not in line and "eng_core_rules" in line
