import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sync-server.sh"


@pytest.fixture
def fake_rsync(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "rsync.log"
    (bin_dir / "rsync").write_text(f'#!/bin/sh\necho "$@" >> {log}\n')
    (bin_dir / "rsync").chmod(0o755)
    local = tmp_path / "local"
    local.mkdir()
    (local / "config.toml").write_text('ref = "main"\n')
    cache = tmp_path / "cache"
    (cache / "gwpdf").mkdir(parents=True)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "AOSCS_LOCAL": str(local),
           "AOSCS_CACHE": str(cache)}
    return env, log


@pytest.mark.parametrize("dest", ["/", "user@host:", "user@host:/", "nonexistent-local-dir", ""])
def test_refuses_risky_destinations(fake_rsync, dest):
    env, log = fake_rsync
    r = subprocess.run(["bash", str(SCRIPT), dest], env=env, capture_output=True, text=True)
    assert r.returncode == 2 and not log.exists()


def test_remote_and_existing_local_destinations_sync(fake_rsync, tmp_path):
    env, log = fake_rsync
    for dest in ("user@host:docker/cheatsheet", str(tmp_path / "local-dest")):
        (tmp_path / "local-dest").mkdir(exist_ok=True)
        r = subprocess.run(["bash", str(SCRIPT), dest], env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    assert len([line for line in log.read_text().splitlines() if "gwpdf" in line]) == 2
