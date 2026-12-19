"""Age of Sigmar cheat sheet generator."""

import tomllib as _tomllib
from pathlib import Path as _Path

try:
    _pyproject = _Path(__file__).resolve().parent.parent / "pyproject.toml"
    __version__ = _tomllib.loads(_pyproject.read_text())["project"]["version"]
except (OSError, KeyError, ValueError):
    __version__ = "0"
# Sent on every outgoing request: some sites (Cloudflare in front of ntfy, for one) refuse Python's default.
USER_AGENT = f"aos-cheatsheet/{__version__} (+https://github.com/davefatkin/aos-cheatsheet)"
