# aos-cheatsheet

Makes a printable cheat sheet for an Age of Sigmar army list. Give it the export from the Warhammer Age of Sigmar app or Sigdex and it builds a PDF that fits on one sheet of paper, printed on both sides.

The sheet has:

- every ability your list can use, sorted by phase and split into your turn and your opponent's turn
- spells and prayers with their casting values and who can cast them
- battle traits, your battle formation, enhancements, regiments of renown, manifestations, and faction terrain
- the universal commands, if you add the core rules file (see below)
- your battle tactic cards
- a compact warscroll for each unit (stats, weapons, keywords, and passive abilities)
- a notes box, if you want one

I used to make these by hand in Word before events. This does the same thing in a few seconds and keeps up with rules updates.

## How it works

Rules come from [opengameproject/aos-data](https://github.com/opengameproject/aos-data), the same BattleScribe data Sigdex uses. It's downloaded on first run and cached in `~/.cache/aos-cheatsheet`. Points always come from your export.

GW's free PDFs (battle profiles, rules updates, faction packs, and battle tactic cards) usually land before the data catches up. For that gap you can put corrected text in a local overrides file. Anything you take from a GW PDF is checked word for word against that PDF, so a typo or a misremembered rule won't make it onto the sheet. Entries changed by an override are marked on the sheet: † for text from a GW PDF, ‡ for text you typed yourself.

The layout starts at two columns per page and shrinks the text until the sheet fits on two pages, switching to three columns if needed. It never goes below 6pt. If it still doesn't fit, it tells you which sections are biggest so you can turn one off.

## Quick start with Docker

Make a folder, paste your list export into a text file in it, and run this from that folder:

```sh
docker run --rm -v "$PWD:/data" ghcr.io/davefatkin/aos-cheatsheet build my-list.txt
```

On Windows PowerShell use `-v "${PWD}:/data"`. On Linux, add `--user "$(id -u):$(id -g)"` so the files it writes belong to you.

The PDF lands in `out/`. Everything else lives in the same folder too: the downloaded data (`.cache/`), any GW PDFs you ingest, and your own `config.toml`, `aliases.toml`, `overrides.toml`, and `core-rules.md`. Wherever this README says `local/`, with Docker that means this folder.

To build the image yourself instead: `docker build -t aos-cheatsheet .`

## Running without Docker

You need:

- Python 3.12 or newer (no other Python packages needed to run it)
- poppler (`pdftotext` and `pdfinfo`), e.g. `sudo apt install poppler-utils`
- a headless Chromium. If you have Playwright's browsers installed it finds `chrome-headless-shell` on its own; otherwise set `CHROME_BIN` to a Chrome or Chromium binary.

Then, from the repo:

```sh
python -m aoscs build my-list.txt
```

The PDF goes to `out/` and your own files go in `local/`.

## Usage

Options:

| Option | What it does |
|---|---|
| `--notes notes.md` | add a notes box at the end |
| `--no-core` | leave out the core rules |
| `--no-tactics` | leave out battle tactic cards |
| `--no-warscrolls` | leave out the warscroll blocks (unit passives go with them) |
| `--columns 2` or `3` | force a column count |
| `--ref BRANCH` | use a different aos-data branch, tag, or commit |
| `--refresh` | download the data again even if the cache is recent |

If a unit or enhancement name in your export doesn't match the data, the build stops and lists the closest matches. It never guesses. Add the right name to `local/aliases.toml` and run it again:

```toml
[aliases]
"kurnoth hunters with greatscythes" = "Kurnoth Hunters with Kurnoth Scythes"
```

Settings can go in `local/config.toml`:

```toml
ref = "main"
out = "out"
core = false        # same as always passing --no-core
tactics = true
warscrolls = true
```

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Built the PDF. This includes a sheet that runs past two pages; the output says so and lists the biggest sections. |
| 2 | Bad command-line usage, such as a mistyped option. |
| 3 | An override's text wasn't found in its source PDF (`build` and `check-overrides`). |
| 4 | A download failed: aos-data with no cached copy (check the `--ref` name and your connection), or a GW PDF in `ingest`. |
| 5 | The faction or Army of Renown wasn't found in the data. Usually the pasted export doesn't start with the list's header line. |
| 6 | Some names didn't match the data. The unmatched names and their closest matches are printed as JSON. |
| 7 | A required program is missing or failed: Chromium, `pdftotext`, or `pdfinfo`. |
| 1 | A bug. Please open an issue with the traceback. |

## Keeping up with GW updates

Download and extract a GW PDF:

```sh
python -m aoscs ingest URL --type profiles --faction Sylvaneth
```

Types are `core`, `profiles`, `errata`, `faction`, `tactic`, and `universal`. This saves the PDF and its text in the cache and records it in `local/sources.toml`. Once you've ingested a battle profiles PDF, every build checks your export's points against it.

Then add anything that differs from the data to `local/overrides.toml`, copying the text from the extracted PDF text:

```toml
[[override]]
target = "unit:Warsong Revenant"   # unit:, enhancement:, formation:, trait:, lore:, tactic:, manifestation:, terrain:
ability = "Some Ability"
action = "replace"                 # replace, add, remove, file_under, stats, weapon
effect = "Text copied from the PDF."
source = "a1b2c3d4"                # the id that ingest printed, or "manual"
page = 3
```

Check them with:

```sh
python -m aoscs check-overrides
```

A build refuses to run if an override's text, ability name, or keywords aren't in its source PDF. Use `source = "manual"` for text you're typing in yourself; those skip the check, and every build reminds you about them. When the data catches up, the build tells you which overrides now match it so you can delete them.

## Core rules

The data doesn't include the universal commands (Rally, Redeploy, All-out Attack, and so on). To get them on the sheet, ingest the core rules PDF and copy them into `local/core-rules.md`:

```
### ALL-OUT ATTACK
Timing: Reaction: You declared an Attack ability
Command: 1
Used By: ...
Effect: ...
Source: <core source id> p31
```

These are checked against the PDF the same way.

## Tests

```sh
python -m venv .venv && .venv/bin/pip install pytest
.venv/bin/pytest
```

The tests use made-up placeholder data. One integration test builds a real list and is skipped unless the aos-data cache exists.

## Legal

This project contains no Games Workshop rules text. Rules data is downloaded from aos-data when you run it, and GW's PDFs are downloaded by you, for your own use. Please don't publish the sheets it makes.

Not affiliated with or endorsed by Games Workshop. Warhammer, Age of Sigmar, and related names are trademarks of Games Workshop Limited.

## License

MIT
