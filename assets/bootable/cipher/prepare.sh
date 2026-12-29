#!/usr/bin/env bash
# On the building computer: collect what install.sh puts on the drive into <folder>. Re-run to pick up changes.
# Models are downloaded here, with your own Hugging Face login, so it never gets onto the drive.
set -euo pipefail
folder=$1
repo=$(cd "$(dirname "$0")/../../.." && pwd)
mkdir -p "$folder/models"

echo "Fetching models (about 23 GB the first time)..."
(cd "$repo/backend" && uv run --no-sync cipher download-models --model-dir "$folder/models")

# About 141 GB the first time. Linked, not copied, when both folders are on one disk.
"$(dirname "$0")/fetch-map.sh"
map=$HOME/data/protomaps/world.pmtiles
[ -e "$map" ] || { echo "The map is still downloading; run this again when it is done."; exit 1; }
[ "$map" -ef "$folder/world.pmtiles" ] || cp --link --force "$map" "$folder/" 2>/dev/null || cp --update "$map" "$folder/"

# The working tree as it is now, without ignored files (.env, node_modules, builds)
cd "$repo"
git ls-files -z --cached --others --exclude-standard -- . ':!assets/paradedb' \
  | while IFS= read -r -d '' file; do [ ! -e "$file" ] || printf '%s\0' "$file"; done \
  | tar --create --null --files-from=- --file "$folder/source.tar"
