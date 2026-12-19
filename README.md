# aos-cheatsheet

Makes a printable cheat sheet for an Age of Sigmar army list. Give it the export from the Warhammer Age of Sigmar app, Sigdex, New Recruit, or War Nexus and it builds a PDF that fits on one sheet of paper, printed on both sides.

The sheet has:

- every ability your list can use, sorted by phase and split into your turn and your opponent's turn
- spells and prayers with their casting values and who can cast them
- battle traits, your battle formation, enhancements, regiments of renown, manifestations, and faction terrain
- the universal commands, if you add the core rules file (see below)
- your battle tactic cards
- a compact warscroll for each unit (stats, weapons, keywords, and passive abilities)
- a notes box, if you want one

I used to make these by hand in Word before events. This does the same thing in a few seconds and keeps up with rules updates. There's also a small [web page](#a-web-page-for-your-club) you can run for your club, so people who'd rather not touch a terminal can make their own.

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
| 2 | Bad command-line usage, such as a mistyped option, or `serve` started without its Access settings. |
| 3 | An override's text wasn't found in its source PDF (`build` and `check-overrides`). |
| 4 | A download failed: aos-data with no cached copy (check the `--ref` name and your connection), or a GW PDF in `ingest`. |
| 5 | The faction or Army of Renown wasn't found in the data. Usually the pasted export doesn't start with the list's header line. |
| 6 | Some names didn't match the data. The unmatched names and their closest matches are printed as JSON. |
| 7 | A required program is missing or failed: Chromium, `pdftotext`, or `pdfinfo`. |
| 1 | A bug. Please open an issue with the traceback. |

## Keeping up with GW updates

When GW publishes new rules, you can bring their free PDFs in before aos-data catches up:

```sh
python -m aoscs ingest URL --type faction --faction Sylvaneth
```

Types are `core`, `profiles`, `errata`, `faction`, `tactic`, and `universal`. Keep several in a list file and ingest them together with `ingest --from FILE`; `python -m aoscs sources` shows what you have and each one's id. Battle profiles are used straight away to check your points. For everything else, you copy what changed from the extracted text into `local/overrides.toml`, and `python -m aoscs check-overrides` makes sure it matches the PDF word for word. The universal commands go in `local/core-rules.md` the same way.

[docs/gw-updates.md](docs/gw-updates.md) walks through it step by step: finding the PDFs, what each type is for, writing overrides, the core rules file, and cleaning up once aos-data catches up.

## A web page for your club

`python -m aoscs serve` runs a small web page where people paste their list and download the sheet. It uses your rule files the same way the command line does, so everyone's sheet gets your overrides, aliases, and core rules. If a name in a list doesn't match, the page shows the closest matches so they can pick one, or leave that unit off.

It has no login of its own. I run mine behind Cloudflare Access, and the page checks the Access token on every request, so it needs your team domain and the Access application's AUD tag. Without them it won't start, unless you pass `--no-access-check`. Only do that where you trust everyone who can reach the port.

To try it on your own machine:

```sh
python -m aoscs serve --no-access-check
```

and open http://127.0.0.1:8080. `--host` and `--port` change where it listens; it only listens on your own machine unless you say otherwise.

| Setting | What it does |
|---|---|
| `ACCESS_TEAM_DOMAIN` | your Access team domain, like `yourteam.cloudflareaccess.com` |
| `ACCESS_AUD` | the AUD tag of the Access application in front of the page |
| `NTFY_URL` | an [ntfy](https://ntfy.sh) topic for alerts: names that didn't match, problems on the server's side, aos-data downloads falling back to the cached copy, and the aos-data branch in your `config.toml` going away or being merged into `main` (checked once a day) |
| `NTFY_TOKEN` | the access token for that topic, if it needs one |
| `NTFY_SHEETS` | set to `1` to also hear about every sheet made |

With Docker Compose:

```yaml
services:
  cheatsheet:
    image: ghcr.io/davefatkin/aos-cheatsheet
    command: ["serve", "--host", "0.0.0.0", "--port", "8080"]
    user: "1000:1000"
    read_only: true
    tmpfs: ["/tmp:size=256m,nosuid,nodev"]
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    mem_limit: 768m
    pids_limit: 256
    env_file: [./cheatsheet.env]
    volumes:
      - ./cheatsheet-data:/data:ro
      - ./cheatsheet-data/.cache/aos-data:/data/.cache/aos-data
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz')"]
      interval: 30s
```

The rule files are mounted read-only; only the aos-data download folder is writable, and it has to exist before the first start. Don't add `init: true`: the server is meant to be the container's first process, where it keeps its environment (and your ntfy token) unreadable to the Chromium it runs, stops cleanly, and cleans up after Chromium itself.

Put it behind your reverse proxy rather than publishing the port. Sheets are kept for an hour, each person can make 20 in ten minutes, and pasted lists are capped at a size no real export comes near.

If Cloudflare is in front of it:

- In the Access application, set the cookie's SameSite attribute to Lax.
- Make sure no cache rule ignores the page's `Cache-Control: no-store`, or a sheet could be served from Cloudflare's cache after it's gone. A rule that caches other files on the same hostname should leave out the page's path.
- Turn Rocket Loader off for it. The page pins its script by hash, and Rocket Loader rewrites scripts, which stops the page working.

To copy your rule files to the server, run `scripts/sync-server.sh user@host:path/to/cheatsheet-data`. It sends `config.toml`, `aliases.toml`, `overrides.toml`, `core-rules.md`, `sources.toml`, and the ingested GW PDF text, replacing what's there, and it won't run against a destination with no folder after the colon. The server downloads aos-data itself.

## Tests

```sh
python -m venv .venv && .venv/bin/pip install pytest
.venv/bin/pytest
```

The tests use made-up placeholder data. Two end-to-end tests build a real list, one from the command line and one through the web page, and are skipped unless the aos-data cache exists.

## Legal

This project contains no Games Workshop rules text. Rules data is downloaded from aos-data when you run it, and GW's PDFs are downloaded by you, for your own use. Please don't publish the sheets it makes.

Not affiliated with or endorsed by Games Workshop. Warhammer, Age of Sigmar, and related names are trademarks of Games Workshop Limited.

## License

MIT
