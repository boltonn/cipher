#!/usr/bin/env bash
# At every start: make the database if it isn't there, and bring one from an older version up to date.
set -euo pipefail
cd /opt/cipher/backend
set -a; . ./.env; set +a
as_postgres() { runuser -u postgres -- psql -d "$1" -AtXqc "$2"; }

if [ -z "$(as_postgres postgres "select 1 from pg_roles where rolname = 'cipher'")" ]; then
  as_postgres postgres "create role cipher login superuser password '$POSTGRES__PASSWORD'"
fi
if [ -z "$(as_postgres postgres "select 1 from pg_database where datname = 'cipher'")" ]; then
  as_postgres postgres "create database cipher owner cipher"
fi
if [ -n "$(as_postgres cipher "select to_regclass('public.alembic_version')")" ]; then
  cd libs/cipher-datastores
  exec runuser -u cipher -- ../../.venv/bin/alembic upgrade head
fi
exec runuser -u cipher -- .venv/bin/cipher create-tables --stamp-head
