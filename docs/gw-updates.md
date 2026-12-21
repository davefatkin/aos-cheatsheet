# Keeping up with GW updates

Rules on the sheet come from [aos-data](https://github.com/opengameproject/aos-data). When Games Workshop publishes something new, aos-data usually catches up within a few days. This guide covers the gap: how to bring GW's own PDFs in, turn what changed into overrides, and know when you can delete them again.

Nothing here is automatic. The tool extracts the text and checks your work, but you decide what changed and copy it in.

## 1. Find the PDF

GW's free PDFs live on the [Warhammer Community downloads page](https://www.warhammer-community.com/en-gb/downloads/warhammer-age-of-sigmar/). The ones that matter here:

| Type | What it is | Why ingest it |
|---|---|---|
| `profiles` | Battle Profiles (points, unit sizes) | Every build checks your export's points against the latest one. |
| `errata` | Rules Updates (errata and FAQs) | Changed wording for abilities, spells, and warscrolls. |
| `faction` | A faction pack, such as a Scourge of Aqshy faction rules PDF | New or replaced enhancements, abilities, and warscrolls. |
| `tactic` | A battle tactic card | Cards that aos-data doesn't have yet. |
| `universal` | Universal manifestations and artefacts | Shared rules every army can take. |
| `core` | The Core Rules | The universal commands, for `core-rules.md` (see step 6). |

Right-click the PDF's download link and copy the link address. You need the direct `.pdf` URL.

## 2. Ingest it

```sh
python -m aoscs ingest URL --type faction --faction Sylvaneth
```

With Docker, run the same command from your folder:

```sh
docker run --rm -v "$PWD:/data" ghcr.io/davefatkin/aos-cheatsheet ingest URL --type faction --faction Sylvaneth
```

It prints three things:

```
source id: a1b2c3d4  (eng_aos_scourge_of_aqshy_sylvaneth)
text:   ~/.cache/aos-cheatsheet/gwpdf/a1b2c3d4.txt
section: ~/.cache/aos-cheatsheet/gwpdf/a1b2c3d4.sylvaneth.txt
```

- The **source id** is how overrides point back to this PDF.
- **text** is the whole PDF as plain text, read column by column.
- **section** is just your army's part of it. It appears when you pass `--faction`, which is worth doing for `errata` (a rules update covers every army) and for `faction` packs.

With Docker these files are in `.cache/gwpdf/` inside your folder. Ingesting also records the PDF in `sources.toml` (`local/sources.toml` without Docker).

For `profiles` there's nothing more to do: the next build compares your points with it and warns about any that differ.

### Several PDFs at once

Most lists need a handful of PDFs: the core rules, the latest battle profiles and rules update, your faction pack, and maybe a tactic card. Rather than ingesting them one by one, list them in a file, one per line:

```
# TYPE      URL                                                     FACTION
core        https://assets.warhammer-community.com/...core-rules.pdf
profiles    https://assets.warhammer-community.com/...profiles.pdf
errata      https://assets.warhammer-community.com/...updates.pdf      Sylvaneth
faction     https://assets.warhammer-community.com/...sylvaneth.pdf    Sylvaneth
tactic      https://assets.warhammer-community.com/...card.pdf
```

and ingest the lot:

```sh
python -m aoscs ingest --from local/pdfs.txt
```

The faction is optional and can have spaces (`Maggotkin of Nurgle`). Lines starting with `#` are skipped. Running it again is safe: a PDF you already have keeps its id. If one download fails, the others still go ahead.

To see what you've ingested:

```sh
python -m aoscs sources
```

```
9813c46e  profiles  2026-12-18  Sylvaneth   battle_profiles_december_2026   (used by the points check)
00ad4a5d  errata    2026-12-18  Sylvaneth   rules_updates_december_2026     (2 overrides)
be0b9d4f  core      2026-12-18  -           core_rules                      (10 core rules)
```

That's where to look up a source id when you write an override.

## 3. Find what changed

Build your sheet as it is now and read it next to the extracted text. For each item in the PDF that your list uses, check whether the sheet already says the same thing. aos-data often already has it, and then there's nothing to do.

Only add an override where the wording differs, or where the PDF has something aos-data doesn't have yet.

Warscroll stat wheels (Move, Health, Save, Control, and so on) are pictures in GW's PDFs, so they don't come through as text. Read those values from the PDF itself (see step 4).

## 4. Write the override

Overrides go in `overrides.toml` (`local/overrides.toml` without Docker). Each one is a `[[override]]` table. Copy text from the extracted text file, not from memory.

```toml
[[override]]
target = "enhancement:Example Artefact"
ability = "Example Artefact"
action = "replace"
effect = "The new effect text, copied from the extracted PDF text."
source = "a1b2c3d4"
page = 1
```

### Targets

| Target | Means |
|---|---|
| `unit:NAME` | A unit, by the name in your export or the name in aos-data |
| `manifestation:NAME` | A manifestation's warscroll |
| `terrain:NAME` | Your faction terrain |
| `enhancement:NAME` | A heroic trait, artefact, or other enhancement |
| `formation:NAME` | Your battle formation |
| `trait:` | Your army's battle traits |
| `lore:NAME` | A spell, prayer, or manifestation lore, by its name in aos-data |
| `tactic:NAME` | A battle tactic card |

Overrides apply to every list you build. If a list doesn't use the target, the build just mentions it.

Sometimes aos-data has two different texts for one enhancement, and a list that takes it stops with "two different texts in the data". A `replace` override with the right text settles it. Keep it until the build tells you to delete it, which happens once aos-data's texts agree.

### Actions

| Action | Use it to | Fields |
|---|---|---|
| `replace` | Change an existing ability | `ability`, plus any of `timing`, `used_by`, `declare`, `effect`, `keywords`, `casting_value`, `chanting_value` |
| `add` | Add an ability aos-data doesn't have | `ability`, `timing`, and the text fields above |
| `remove` | Drop an ability that no longer exists | `ability` |
| `file_under` | Also list a passive ability under a phase | `ability`, `phases = ["combat:any"]` |
| `stats` | Fix a warscroll's stats | `stats = { move = "6\"", health = "7" }` (also `save`, `control`, `ward`, `banishment`) |
| `weapon` | Fix one weapon line | `weapon = { name = "Example Blade", atk = "4", dmg = "2" }` (also `rng`, `hit`, `wnd`, `rnd`, `abilities`) |

For `file_under`, a phase is one of `deployment`, `start_round`, `start_turn`, `hero`, `movement`, `shooting`, `charge`, `combat`, or `end_turn`, and a side is `your`, `enemy`, or `any`.

Battle tactic cards use `card` for the opening text and `tiers` for the three parts:

```toml
[[override]]
target = "tactic:Example Card"
action = "add"
card = "The card's opening text."
tiers = [
  ["Affray: Example One", "What completes it."],
  ["Strike: Example Two", "What completes it."],
  ["Domination: Example Three", "What completes it."],
]
source = "e5f6a7b8"
```

`add` only puts a card on the sheet if your export names it.

### Source and marks

- `source` is the id from step 2. The sheet marks the entry with †.
- For text you type yourself, such as stats read off a stat wheel, use `source = "manual"`. Those aren't checked against a PDF, the sheet marks them with ‡, and every build reminds you about them.
- Add `check = true` to anything you read off an image. Every build reminds you to double-check it.
- `page` is optional and only for your own reference.

## 5. Check it

```sh
python -m aoscs check-overrides
```

Every override that cites a PDF must match that PDF word for word: its text, its ability name, and its keywords. A build won't run until they do. The check ignores:

- capital letters, spacing, and line breaks
- straight and curly quotes
- the `**bold**` and `^^keyword^^` markup aos-data uses

It does not ignore hyphens or minus signs, so "-1" and "1" are different. A word the PDF split across two lines matches either way, so `re-roll` and `lamentiri` both work.

Casting and chanting values aren't checked, because a bare number would always be found somewhere in the PDF. Double-check those yourself.

## 6. Core rules

aos-data doesn't include the universal commands (Rally, Redeploy, All-out Attack, and so on). To get them on the sheet, ingest the Core Rules PDF with `--type core` and copy the commands into `core-rules.md` (`local/core-rules.md` without Docker), one block each:

```
### ALL-OUT ATTACK
Timing: Reaction: You declared an Attack ability
Command: 1
Used By: The unit using that Attack ability.
Effect: The effect text, copied from the PDF.
Source: <core source id> p31
```

- `Timing` is the line above the command's name in the PDF. It decides which phase it's listed under.
- `Command` is its command point cost.
- `Used By`, `Declare`, and `Effect` are copied as printed. Use whichever the command has.
- `Source` is required: the source id and page. Without it the check fails.

These are checked the same way as overrides. Leave them out of a single build with `--no-core`, or all builds with `core = false` in `config.toml`.

## 7. When GW replaces a PDF

New battle profiles and rules updates replace the old ones. When one comes out:

1. Change that line in your PDF list (or ingest the new URL) and run `ingest --from` again.
2. Run `python -m aoscs sources`. The points check always uses the most recently ingested battle profiles; the older one shows as replaced.
3. Read the new PDF's text for your army. For each override that cites the old PDF, change its `source` to the new id if the wording is the same, update the text if it changed, or delete it if the new PDF dropped it.
4. Run `check-overrides`.

Every override names its own PDF, so it doesn't matter what order you ingested them in. If two overrides change the same thing, the one further down `overrides.toml` wins.

## 8. When aos-data catches up

Every build tells you about overrides that now say exactly what aos-data says ("matches data; delete it"). Delete those. If you want the newest data before the weekly refresh, build with `--refresh`.
