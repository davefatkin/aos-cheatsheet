#!/usr/bin/env bash
# Copy your rule files to the server that runs the web page.
#
#   scripts/sync-server.sh user@host:path/to/data
#
# Sends config.toml, aliases.toml, overrides.toml, core-rules.md, and sources.toml (whichever exist in
# your local folder) and the ingested GW PDF text in .cache/gwpdf/. It never sends aos-data: the server
# downloads that itself.
set -euo pipefail

if [ $# -ne 1 ] || [ -z "$1" ]; then
  echo "usage: $0 DEST   (an rsync destination, such as user@host:path/to/data)" >&2
  exit 2
fi
dest=${1%/}
# --delete runs on .cache/gwpdf/ under DEST, so DEST must be a real folder: a remote path after the
# colon, or a local folder that already exists. Never the root.
case "$dest" in
  *:*) path=${dest#*:}
       if [ -z "$path" ] || [ "$path" = "/" ] || [ -z "${dest%%:*}" ]; then
         echo "error: give a folder after the colon, such as user@host:docker/cheatsheet" >&2
         exit 2
       fi ;;
  *)   if [ ! -d "$dest" ] || [ "$(cd "$dest" && pwd -P)" = "/" ]; then
         echo "error: $dest isn't an existing folder (or it's the root)" >&2
         exit 2
       fi ;;
esac
local_dir=${AOSCS_LOCAL:-local}
cache_dir=${AOSCS_CACHE:-$HOME/.cache/aos-cheatsheet}

files=()
for f in config.toml aliases.toml overrides.toml core-rules.md sources.toml; do
  [ -f "$local_dir/$f" ] && files+=("$local_dir/$f")
done
if [ ${#files[@]} -gt 0 ]; then
  rsync -av --mkpath -- "${files[@]}" "$dest/"
fi
if [ -d "$cache_dir/gwpdf" ]; then
  rsync -av --mkpath --delete -- "$cache_dir/gwpdf/" "$dest/.cache/gwpdf/"
fi
