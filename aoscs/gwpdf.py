"""Ingest GW's free update PDFs: fetch, cache, column-aware text extraction, and profiles."""
from __future__ import annotations

import hashlib
import html
import re
import subprocess
import tomllib
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from aoscs.model import ListSpec
from aoscs.resolve import normalize

TYPES = ("core", "profiles", "errata", "faction", "tactic", "universal")
FOLDS_ENHANCEMENTS = {"gw", "newrecruit"}   # apps whose unit points already include enhancement costs

Block = tuple[float, float, float, float, list[str]]  # xMin, yMin, xMax, yMax, lines


@dataclass
class Source:
    id: str
    url: str
    type: str
    faction: str | None
    title: str
    sha256: str
    fetched: str


# --- text extraction -----------------------------------------------------------

def order_blocks(blocks: list[Block], width: float) -> list[Block]:
    """Reading order for GW's one- and two-column pages.

    A block crossing the page center (headings, full-width text) splits the page into
    bands; inside a band the left column is read before the right one.
    """
    c = width / 2

    def spans(b: Block) -> bool:
        return b[0] < c - 4 and b[2] > c + 4

    out: list[Block] = []
    band: list[Block] = []

    def flush():
        out.extend(sorted((b for b in band if b[2] <= c + 4), key=lambda b: b[1]))
        out.extend(sorted((b for b in band if b[2] > c + 4), key=lambda b: b[1]))
        band.clear()

    for b in sorted(blocks, key=lambda b: (b[1], b[0])):
        if spans(b):
            flush()
            out.append(b)
        else:
            band.append(b)
    flush()
    return out


_PAGE = re.compile(r'<page width="([\d.]+)" height="[\d.]+">(.*?)</page>', re.S)
_BLOCK = re.compile(r'<block xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</block>', re.S)
_LINE = re.compile(r"<line[^>]*>(.*?)</line>", re.S)
_WORD = re.compile(r"<word[^>]*>(.*?)</word>", re.S)


def _clean_text(text: str) -> str:
    return text.replace("\u2011", "-").replace("\u00ad", "")


def extract_columns(pdf: Path) -> str:
    xml = subprocess.run(["pdftotext", "-bbox-layout", str(pdf), "-"],
                         capture_output=True, text=True, check=True).stdout
    pages = []
    for width, body in _PAGE.findall(xml):
        blocks: list[Block] = []
        for x0, y0, x1, y1, inner in _BLOCK.findall(body):
            lines = [" ".join(html.unescape(w) for w in _WORD.findall(l)) for l in _LINE.findall(inner)]
            blocks.append((float(x0), float(y0), float(x1), float(y1), lines))
        pages.append("\n".join("\n".join(b[4]) for b in order_blocks(blocks, float(width))))
    return _clean_text("\n\f\n".join(pages))


def extract_layout(pdf: Path) -> str:
    out = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    return _clean_text(out)


def _squash(line: str) -> str:
    return re.sub(r"[\s\u00a0]+", "", line).upper()


def find_section(text: str, faction: str, known_factions: list[str]) -> str:
    """Text from the faction's heading up to the next other faction's heading ('' if none)."""
    mine = {_squash(faction), _squash("BATTLETOME: " + faction)}
    others = set()
    for f in known_factions:
        if normalize(f) != normalize(faction):
            others |= {_squash(f), _squash("BATTLETOME: " + f)}
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if _squash(l) in mine), None)
    if start is None:
        return ""
    end = next((i for i in range(start + 1, len(lines)) if _squash(lines[i]) in others), len(lines))
    return "\n".join(lines[start:end])


# --- battle profiles -----------------------------------------------------------

_ROW = re.compile(r"^(?P<name>.*?)\s{2,}(?P<size>\d+)\s+(?P<pts>\d+)(?:\s*\([+-]\d+\))?(?:\s{2,}|$)")
_HEADER = re.compile(r"^\s*(HEROES|UNITS|MANIFESTATIONS|FACTION TERRAIN|REGIMENTS OF RENOWN)\s{2,}UNIT SIZE")


def _join_split_letter(fragment: str) -> str:
    # "K  urnoth Hunters" / "S courge of Aqshy" -> "Kurnoth Hunters" / "Scourge of Aqshy"
    return re.sub(r"^([A-Z])\s+([a-z])", r"\1\2", fragment.strip())


def _faction_heading(line: str, faction: str) -> bool | None:
    """True if this line is the target faction's heading, False if another heading."""
    s = line.strip()
    s = re.sub(r"\s{2,}UPDATED$", "", s).strip()
    if not s or not re.fullmatch(r"[A-Z][A-Z’'\- ,]+", s) or len(s) > 40:
        return None
    if s in ("BATTLE PROFILES", "HEROES", "UNITS"):
        return None
    return _squash(s) == _squash(faction)


def parse_profiles(layout_text: str, faction: str) -> dict[str, int]:
    out: dict[str, int] = {}
    in_faction = False
    pending = ""          # name fragment from a ✹ line, waiting for its row
    last: str | None = None  # name of the last row, for wrapped continuations
    since_row = 99
    for raw in layout_text.splitlines():
        line = raw.replace("\x07", "").rstrip()  # "updated" marker glyph sits inside drop-cap names
        if not line.strip():
            continue
        if "UNIT SIZE" not in line and (h := _faction_heading(line, faction)) is not None:
            in_faction, pending, last = h, "", None
            continue
        if not in_faction or _HEADER.match(line):
            continue
        since_row += 1
        stripped = line.strip()
        if stripped.startswith("✹"):
            frag = re.split(r"\s{2,}", stripped.lstrip("✹").strip())[0] if stripped.lstrip("✹").strip() else ""
            m = _ROW.match(stripped.lstrip("✹").strip())
            if m:  # name and numbers on the same line ("✹K  urnoth Hunters with   3   170 (-20)")
                name = _join_split_letter(m.group("name"))
                out[name] = int(m.group("pts"))
                last, since_row, pending = name, 0, ""
            else:
                pending = frag
            continue
        m = _ROW.match(line)
        if m:
            body = m.group("name").strip()
            if pending:
                if len(pending) <= 2 and " " not in pending:
                    name = pending + body          # "A" + "larielle ..." / "Th" + "e Lady ..."
                else:
                    name = _join_split_letter(pending) + (" " + body if body else "")
            else:
                name = body
            name = re.sub(r"\s+", " ", name).strip()
            out[name] = int(m.group("pts"))
            last, since_row, pending = name, 0, ""
            continue
        indent = len(line) - len(line.lstrip())
        if last and since_row <= 2 and indent < 12:
            frag = re.split(r"\s{2,}", stripped)[0]
            new = re.sub(r"\s+", " ", f"{last} {frag}").strip()
            out[new] = out.pop(last)
            last = new
    return out


def points_warnings(spec: ListSpec, profiles: dict[str, int], aliases: dict[str, str]) -> list[str]:
    by_norm = {normalize(k): v for k, v in profiles.items()}
    reverse = {normalize(v): k for k, v in aliases.items()}  # data name -> GW (normalized) name
    out = []
    for u in spec.units:
        n = normalize(u.name)
        base = by_norm.get(n)
        if base is None and n in reverse:
            base = by_norm.get(reverse[n])
        if base is None:
            out.append(f"{u.name}: no Battle Profiles entry")
            continue
        mult = 2 if u.reinforced else 1
        enh = sum(c or 0 for _, c in u.enhancements) if spec.app in FOLDS_ENHANCEMENTS else 0
        expected = base * mult + enh
        if u.points is not None and u.points != expected:
            how = f"{mult}×{base}" if mult > 1 else f"{base}"
            if enh:
                how += f" + {enh}"
            out.append(f"{u.name}: export {u.points} vs Battle Profiles {expected} ({how})")
    return out


# --- ingest / cache ------------------------------------------------------------

def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _pdf_title(pdf: Path, url: str) -> str:
    try:
        info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
        m = re.search(r"^Title:\s*(.+)$", info, re.M)
        if m and m.group(1).strip():
            return m.group(1).strip()
    except FileNotFoundError:
        pass
    name = url.rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"\.pdf$", "", name, flags=re.I) or pdf.stem


def load_sources(path: Path) -> list[Source]:
    path = Path(path)
    if not path.exists():
        return []
    return [Source(**row) for row in tomllib.loads(path.read_text()).get("source", [])]


def _toml_str(v) -> str:
    if v is None:
        return '""'
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_sources(path: Path, sources: list[Source]) -> None:
    parts = []
    for s in sources:
        parts.append("[[source]]\n" + "".join(f"{k} = {_toml_str(v)}\n" for k, v in asdict(s).items()))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(parts))


def pdf_dir(cache: Path) -> Path:
    return Path(cache) / "gwpdf"


def ingest(url: str, type: str, faction: str | None, cache: Path, sources_path: Path,
           opener=urllib.request.urlopen, known_factions: list[str] | None = None) -> Source:
    if type not in TYPES:
        raise ValueError(f"type must be one of {TYPES}")
    with opener(url, timeout=30) as r:
        blob = r.read()
    sha = hashlib.sha256(blob).hexdigest()
    sid = sha[:8]
    d = pdf_dir(cache)
    d.mkdir(parents=True, exist_ok=True)
    pdf = d / f"{sid}.pdf"
    pdf.write_bytes(blob)
    text = extract_columns(pdf)
    (d / f"{sid}.txt").write_text(text)
    (d / f"{sid}.layout.txt").write_text(extract_layout(pdf))
    if faction:
        section = find_section(text, faction, known_factions or [faction]) or text
        (d / f"{sid}.{_slug(faction)}.txt").write_text(section)
    src = Source(id=sid, url=url, type=type, faction=faction or "", title=_pdf_title(pdf, url), sha256=sha,
                 fetched=date.today().isoformat())
    sources = [s for s in load_sources(sources_path) if s.id != sid]
    sources.append(src)
    save_sources(sources_path, sources)
    return src


def source_text(sid: str, cache: Path) -> str:
    p = pdf_dir(cache) / f"{sid}.txt"
    if not p.exists():
        raise FileNotFoundError(p)
    return p.read_text()


def gw_names(spec: ListSpec, profiles: dict[str, int], aliases: dict[str, str]) -> None:
    """Show GW's unit names, as Battle Profiles spells them, when the export used the data's names (Sigdex)."""
    by_norm = {normalize(k): k for k in profiles}
    gw_for: dict[str, list[str]] = {}   # data name -> GW names aliased to it (normalized)
    for gw, data in aliases.items():
        gw_for.setdefault(normalize(data), []).append(gw)
    for u in spec.units:
        n = normalize(u.name)
        if n in by_norm:
            u.name = by_norm[n]
            continue
        for gw in gw_for.get(n, []):
            if gw in by_norm:
                u.name = by_norm[gw]
                break


def current_profiles(sources: list[Source]) -> Source | None:
    """The battle profiles PDF the points check uses: the most recently ingested one."""
    profs = [s for s in sources if s.type == "profiles"]
    return sorted(profs, key=lambda s: s.fetched)[-1] if profs else None


def latest_profiles(sources: list[Source], cache: Path, faction: str) -> tuple[Source, dict[str, int]] | None:
    src = current_profiles(sources)
    if src is None:
        return None
    layout = (pdf_dir(cache) / f"{src.id}.layout.txt").read_text()
    return src, parse_profiles(layout, faction)
