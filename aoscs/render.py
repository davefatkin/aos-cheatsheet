"""Render a Sheet to a standalone print HTML document."""
from __future__ import annotations

import html
import re
from pathlib import Path

from aoscs.model import Ability, ArmyUnit, Sheet, Warscroll

CSS = (Path(__file__).resolve().parent.parent / "templates" / "sheet.css").read_text()
# Lists can come from anyone through the web page, and Chromium prints this page from a file:// URL.
# Even if escaping ever slips, the page may not run scripts or load anything: no network, no local files.
CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'"


def fmt(text: str) -> str:
    """Escape, then turn the data's light markup into HTML."""
    out = html.escape(text or "", quote=False)
    out = re.sub(r"\^\^(.+?)\^\^", lambda m: f'<span class="kw">{m.group(1).upper()}</span>', out)
    # "***x**: y*" is bold inside italics; treat each "**" as one token so the tags nest
    out = re.sub(r"\*\*\*(?=\S)", "*\x00", out)
    out = re.sub(r"(?<=\S)\*\*\*", "\x00*", out)
    out = out.replace("**", "\x00")
    out = re.sub(r"\*(?=\S)([^*]+?)(?<=\S)\*", r"<i>\1</i>", out)
    out = re.sub("\x00(.+?)\x00", r"<b>\1</b>", out).replace("\x00", "**")
    return re.sub(r"\n\s*\n+", "\n", out.strip()).replace("\n", "<br>")


def _entry(label: str, a: Ability, badge: str | None) -> str:
    head = f"{fmt(label)} - {fmt(a.name)}" if label else fmt(a.name)
    parts = [f'<span class="label">{head}</span>']
    if badge:
        parts.append(f'<span class="badge">{fmt(badge)}</span>')
    if a.overridden:   # † from a GW PDF, ‡ typed by hand
        mark = "‡" if a.origin == "manual" else "†"
        parts.append(f'<span class="dagger" title="{html.escape(a.cite or a.origin, quote=True)}">{mark}</span>')
    if a.timing.reaction:
        parts.append(f'<span class="k">Reaction:</span> {fmt(a.timing.reaction)}')
    if a.used_by:
        parts.append(f'<span class="k">Used By:</span> {fmt(a.used_by)}')
    if a.declare:
        parts.append(f'<span class="k">Declare:</span> {fmt(a.declare)}')
    if a.effect:
        parts.append(f'<span class="k">Effect:</span> {fmt(a.effect)}')
    return '<div class="entry">' + " ".join(parts) + "</div>"


def _regiment_line(item) -> str:
    """Which regiment(s) the unit is in, whether it's the General, and its enhancements."""
    if not isinstance(item, ArmyUnit) or not item.regiments:
        return ""
    names = list(dict.fromkeys("Regiment of Renown" if r.startswith("Regiment of Renown") else r
                               for r in item.regiments))
    text = ", ".join(names) + (" · General" if item.entry.general else "")
    if item.enhancements:
        text += " · " + ", ".join(item.enhancements)
    return f'<div class="regiment">{fmt(text)}</div>'


def _size_parts(w: Warscroll, entry) -> list[str]:
    parts = []
    if w.models_min:
        n = w.models_min * (2 if entry and entry.reinforced else 1)
        parts.append(f"{n} model{'s' if n != 1 else ''}")
    if entry and entry.points is not None:
        regiment = entry.regiment.startswith("Regiment of Renown")
        parts.append(f"{entry.points} pts" + (" (regiment)" if regiment else ""))
    return parts


def _warscroll(item) -> str:
    entry = item.entry if isinstance(item, ArmyUnit) else None
    w: Warscroll = item.warscroll if isinstance(item, ArmyUnit) else item
    count = item.count if isinstance(item, ArmyUnit) else 1
    copies = item.entries if isinstance(item, ArmyUnit) and item.entries else ([entry] if entry else [])
    differ = len({(e.reinforced, e.points) for e in copies}) > 1
    if differ:   # e.g. one reinforced copy and one not: show each
        size_text = " + ".join(" · ".join(_size_parts(w, e)) for e in copies)
    else:
        parts = _size_parts(w, entry)
        if count > 1:
            parts.append(f"×{count}")
        size_text = " · ".join(parts)
    stats = [("Move", w.move), ("Health", w.health), ("Save", w.save)]
    stats.append(("Banishment", w.banishment) if w.kind == "manifestation" else ("Control", w.control))
    if w.ward:
        stats.append(("Ward", w.ward))
    out = [f'<div class="warscroll"><div class="whead"><span class="wname">{fmt(w.name)}</span>'
           f'<span class="size">{fmt(size_text)}</span></div>',
           _regiment_line(item),
           '<div class="stats">' + "".join(f"<span><b>{k}</b>{fmt(v)}</span>" for k, v in stats if v) + "</div>"]
    if w.weapons:
        rows = "".join(
            f"<tr><td>{fmt(x.name)}</td><td>{fmt(x.rng or '-')}</td><td>{fmt(x.atk)}</td><td>{fmt(x.hit)}</td>"
            f"<td>{fmt(x.wnd)}</td><td>{fmt(x.rnd)}</td><td>{fmt(x.dmg)}</td>"
            f"<td class=\"wab\">{fmt('' if x.abilities in ('-', '') else x.abilities)}</td></tr>"
            for x in sorted(w.weapons, key=lambda x: x.kind != "ranged"))  # ranged first, as GW prints them
        out.append('<table class="weapons"><tr><th>Weapon</th><th>Rng</th><th>Atk</th><th>Hit</th><th>Wnd</th>'
                   f"<th>Rnd</th><th>Dmg</th><th class=\"wab\">Ability</th></tr>{rows}</table>")
    for a in w.abilities:
        if a.timing.passive:
            out.append(_entry("", a, None))
    if w.keywords:
        out.append(f'<div class="keywords">{fmt(", ".join(w.keywords))}</div>')
    out.append("</div>")
    return "".join(out)


def render_html(sheet: Sheet, columns: int, font_pt: float) -> str:
    css = (CSS.replace("{{FONT}}", f"{font_pt:g}").replace("{{COLUMNS}}", str(columns))
           .replace("{{FONT_H}}", f"{font_pt + 3:g}").replace("{{FONT_B}}", f"{font_pt + 1:g}")
           .replace("{{FONT_S}}", f"{max(6.0, round(font_pt * 0.85, 2)):g}"))  # never below the 6pt floor
    h = sheet.header
    meta = [h.get("faction"), h.get("formation"), h.get("points") and f"{h['points']} pts",
            h.get("drops") and f"Drops {h['drops']}", h.get("app")]
    body = [f'<header class="top"><span class="name">{fmt(h.get("name", ""))}</span>'
            + "".join(f'<span class="meta">{fmt(m)}</span>' for m in meta if m) + "</header>"]
    for s in sheet.sections:
        body.append(f"<h2>{fmt(s.title)}</h2>")
        for b in s.blocks:
            if b.title.lower() != s.title.lower():
                body.append(f"<h3>{fmt(b.title)}</h3>")
            body.extend(_entry(e.label, e.ability, e.badge) for e in b.entries)
    if sheet.tactic_cards:
        body.append("<h2>Battle Tactics</h2>")
        for c in sheet.tactic_cards:
            tiers = "".join(f'<div><span class="k">{fmt(t)}:</span> {fmt(x)}</div>' for t, x in c.tiers)
            body.append(f'<div class="card"><span class="cname">{fmt(c.name)}</span> {fmt(c.card)}{tiers}</div>')
    if sheet.warscrolls:
        body.append("<h2>Warscrolls</h2>")
        body.extend(_warscroll(w) for w in sheet.warscrolls)
    if sheet.notes:
        body.append(f'<div class="notes"><b>Notes</b><br>{fmt(sheet.notes)}</div>')
    body.append(f"<footer>{fmt(sheet.footer)}</footer>")
    title = fmt(h.get("name", "Cheat sheet"))
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}"><title>{title}</title>'
            f"<style>{css}</style></head><body><div class=\"sheet\">{''.join(body)}</div></body></html>")
