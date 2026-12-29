#!/usr/bin/env bash
# Download the street map of the world (Protomaps, about 141 GB) into <folder>, on the building computer.
# Stop it or lose the network at any time: it goes on from the last byte, by itself or when run again.
set -euo pipefail
folder=${1:-$HOME/data/protomaps}
site=https://build.protomaps.com
mkdir -p "$folder"
cd "$folder"
exec 9> .lock
flock --nonblock 9 || { echo "Already downloading into $folder"; exit 0; }
[ ! -e world.pmtiles ] || { echo "The map is in $folder/world.pmtiles"; exit 0; }

# The same build until it is finished: a new one comes out every day.
[ -s build.json ] || curl --fail --silent --show-error --retry 20 --retry-connrefused https://build-metadata.protomaps.dev/builds.json \
  | python3 -c 'import json, sys; print(json.dumps(json.load(sys.stdin)[-1]))' > build.json
read -r name size md5 < <(python3 -c 'import json; b = json.load(open("build.json")); print(b["key"], b["size"], b["md5sum"])')
part=$name.part

have() { stat --format %s "$part" 2>/dev/null || echo 0; }
while [ "$(have)" -lt "$size" ]; do
  echo "$(date '+%F %T')  $(($(have) / 1000000000)) of $((size / 1000000000)) GB"
  # A connection slower than 10 KB/s for 30 seconds counts as lost.
  status=0
  curl --fail --silent --show-error --continue-at - --connect-timeout 20 --speed-limit 10000 --speed-time 30 \
    --output "$part" "$site/$name" || status=$?
  if [ "$status" = 22 ] && [ "$(curl --silent --head --output /dev/null --write-out '%{http_code}' "$site/$name")" = 404 ]; then
    echo "Protomaps no longer has $name. Delete $folder/build.json and $folder/$part to start on the newest map."
    exit 1
  fi
  [ "$status" = 0 ] || sleep 10
done

echo "$(date '+%F %T')  Downloaded; checking it"
if [ "$(openssl dgst -md5 -binary "$part" | base64)" != "$md5" ]; then
  mv "$part" "$name.damaged"
  echo "It doesn't match its checksum: kept as $folder/$name.damaged. Run this again to download it again."
  exit 1
fi
mv "$part" world.pmtiles
echo "$(date '+%F %T')  Ready: $folder/world.pmtiles"
