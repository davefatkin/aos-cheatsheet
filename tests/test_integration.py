"""End to end against the real aos-data cache (skipped when absent)."""
import tomllib
from pathlib import Path

import pytest

import aoscs.cli as cli

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "local" / "config.toml"
REF = tomllib.loads(CFG.read_text()).get("ref", "main") if CFG.exists() else "main"
CACHE = Path.home() / ".cache" / "aos-cheatsheet" / "aos-data" / REF


@pytest.mark.skipif(not (CACHE / "meta.json").exists(), reason="no real aos-data cache")
def test_sample_list_builds(tmp_path, capsys):
    rc = cli.main(["build", str(ROOT / "tests/fixtures/lists/sample-gwapp.txt"), "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert (tmp_path / "swordfish-ii.pdf").exists()
    assert "unknown timing" not in out
    pages = int(out.split("pages: ")[1].split()[0])
    assert pages <= 2 or "OVERFLOW" in out
