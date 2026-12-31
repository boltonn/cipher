#!/usr/bin/env bash
# Put Cipher on the drive: Postgres, the app and its models. Runs inside the new system, after ../base/install.sh.
#   install.sh <folder prepare.sh filled>
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
prepared=$1
here=$(dirname "$0")
app=/opt/cipher
PG_SEARCH=0.25.10
PG_SEARCH_SHA256=7e8fa28edeacb06774ef015c862d6444df4b289db45ded9fe6aca96c2cb7b566

curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/keyrings/postgresql.asc
echo "deb [signed-by=/usr/share/keyrings/postgresql.asc] https://apt.postgresql.org/pub/repos/apt noble-pgdg main" \
  > /etc/apt/sources.list.d/postgresql.list
curl -fsSL https://dl.google.com/linux/linux_signing_key.pub -o /usr/share/keyrings/google.asc
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google.asc] https://dl.google.com/linux/chrome/deb stable main" \
  > /etc/apt/sources.list.d/google-chrome.list
apt-get update

# The database outlives the system, so its owner needs the same number after every update.
getent group postgres > /dev/null || groupadd --system --gid 150 postgres
id postgres > /dev/null 2>&1 \
  || useradd --system --uid 150 --gid postgres --home-dir /var/lib/postgresql --shell /bin/bash postgres
mkdir -p /etc/postgresql-common/createcluster.d
echo 'create_main_cluster = false' > /etc/postgresql-common/createcluster.d/cipher.conf
curl -fsSL -o /tmp/pg_search.deb \
  "https://github.com/paradedb/paradedb/releases/download/v$PG_SEARCH/postgresql-18-pg-search_$PG_SEARCH-1PARADEDB-noble_amd64.deb"
echo "$PG_SEARCH_SHA256  /tmp/pg_search.deb" | sha256sum --check --quiet
# pgvector stays on the 0.8 Cipher is used with; 1.0 is out but untried
apt-get install -y postgresql-18 'postgresql-18-pgvector=0.8.*' postgresql-18-postgis-3 /tmp/pg_search.deb \
  7zip google-chrome-stable python3-dev
rm /tmp/pg_search.deb
# Uses the database already on the data partition, if there is one
pg_createcluster 18 main --datadir=/data/postgres --locale=C.UTF-8
cp "$here/postgres.conf" /etc/postgresql/18/main/conf.d/cipher.conf

mkdir -p $app /data/models /data/cipher /drives
tar --extract --no-same-owner --file "$prepared/source.tar" --directory $app
cat $app/assets/bootable/cipher.env $app/assets/bootable/cipher/drive.env "$prepared/models.env" > $app/backend/.env
cp -r --update --no-preserve=ownership --preserve=timestamps "$prepared/models/." /data/models/
# Stays on the data partition: an update only copies a newer one
cp --update --no-preserve=ownership --preserve=timestamps "$prepared/world.pmtiles" /data/
chown -R cipher:cipher $app /data/models /data/cipher /data/world.pmtiles

pnpm=$(node -p "require('$app/frontend/package.json').packageManager")
npm install --global "$pnpm"
install -d -o cipher -g cipher /cache/cipher/build
runuser -u cipher -- env HOME=/home/cipher UV_CACHE_DIR=/cache/cipher/build/uv UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
  bash -euo pipefail -c "
    cd $app/backend
    uv sync --frozen --extra bootable --extra api
    .venv/bin/pyvllm install
    cd ../frontend
    pnpm install --frozen-lockfile --store-dir /cache/cipher/build/pnpm
    NEXT_PUBLIC_API_URL=http://localhost:8000/api \\
    NEXT_PUBLIC_MAP_FILE_URL=http://localhost:8000/api/map/world.pmtiles \\
      node_modules/.bin/next build"

cp "$here"/services/*.service /etc/systemd/system/
systemctl enable cipher-database cipher-api cipher-worker-cpu cipher-worker-gpu cipher-web
cp "$here/cipher.desktop" /usr/share/applications/
cp "$here/cipher.desktop" /etc/xdg/autostart/
