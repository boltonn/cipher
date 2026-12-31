#!/usr/bin/env bash
# On the building computer: collect what install.sh puts on the drive into <folder>. Re-run to pick up changes.
# Models are downloaded here, with your own Hugging Face login, so it never gets onto the drive.
set -euo pipefail
folder=$1
repo=$(cd "$(dirname "$0")/../../.." && pwd)
mkdir -p "$folder/models"

# Models this computer already has are linked in, so only the missing ones are downloaded.
reuse() { # <model here> <its name on the drive>
  if [ -d "$1" ]; then
    mkdir -p "$folder/models/$2"
    rsync --archive --ignore-existing --link-dest="$1" --exclude=.cache --exclude='*.bin' "$1/" "$folder/models/$2/"
  elif [ -e "$1" ] && [ ! -e "$folder/models/$2" ]; then
    mkdir -p "$(dirname "$folder/models/$2")"
    cp --link "$1" "$folder/models/$2" 2> /dev/null || cp "$1" "$folder/models/$2"
  fi
}
here=$HOME/models
reuse "$here/translation/gemma-4-E4B-it" gemma-4-E4B-it
reuse "$here/transformers/jina-embeddings-v5-text-small" jina-embeddings-v5-text-small
reuse "$here/transformers/clip-vit-base-patch16" clip-vit-base-patch16
reuse "$here/gliner/gliner2.5-multi-v1" gliner2.5-multi-v1
reuse "$here/nerd/nerd-canon-v3" nerd-canon-v3
reuse "$here/insightface/models/buffalo_l" insightface/models/buffalo_l
reuse "$here/fasttext/lid.176.bin" fasttext/lid.176.bin
for file in plate/cct_s_v2_global.onnx plate/cct_s_v2_global_plate_config.yaml \
            plate/yolo-v9-t-384-license-plates-end2end.onnx detect/yolo26s.pt; do
  reuse "$here/blackbox/$file" "plates/${file##*/}"
done

# The NER model this computer is set to use, which may be newer than the published one
nerd=$(sed -n 's/^NERD_MODEL_DIR=//p' "$repo/backend/.env" 2> /dev/null | tail -1)
nerd=${nerd//'${HOME}'/$HOME}
: > "$folder/models.env"
if [ -d "$nerd" ]; then
  name=$(basename "$nerd")
  rsync --archive --link-dest="$nerd" --exclude='*.bin' "$nerd/" "$folder/models/$name/"
  echo "NERD_MODEL_DIR=/data/models/$name" > "$folder/models.env"
  echo "NER model: $name"
fi

echo "Checking the models and fetching any that are missing (about 23 GB if none are here)..."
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
