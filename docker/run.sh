#!/bin/bash
# Keep the server, projection and native databases together for this one installation.
set -euo pipefail
umask 077
cd /opt/ownbook
storage="$PWD/data/tryton"
export PGDATA="$storage/cluster" PGHOST=127.0.0.1 PGPORT=25488 PGUSER=tryton
export TRYTOND_CONFIG="$storage/tryton.conf" TRYTONPASSFILE="$storage/admin.pass"
mkdir -p "$storage"
exec 9>"$storage/launch.lock"
flock -n 9 || { echo "This volume is already open." >&2; exit 1; }
if [[ -f "$PGDATA/PG_VERSION" || -f "$storage/initialized" ]]; then
  [[ -s "$TRYTOND_CONFIG" && -s "$storage/pg.env" && -s "$PGDATA/PG_VERSION" ]] ||
    { echo "Incomplete storage. Restore the complete volume." >&2; exit 1; }
fi
source ./configure.sh
export PGPASSWORD
PGPASSWORD="$(sed -n 's/^POSTGRES_PASSWORD=//p' "$storage/pg.env")"
[[ "$PGPASSWORD" =~ ^[0-9a-f]{48}$ ]]
if [[ ! -s "$PGDATA/PG_VERSION" ]]; then
  [[ ! -e data/workspaces && ! -e "$PGDATA" ]] || { echo "Incomplete cluster." >&2; exit 1; }
  initdb -D "$PGDATA" -U tryton --auth=scram-sha-256 --pwfile=<(printf '%s\n' "$PGPASSWORD") --encoding=UTF8 --locale=C >/dev/null
fi
api=''
stop() {
  trap - TERM INT EXIT
  if [[ -n "$api" ]]; then kill -TERM "$api" 2>/dev/null || true; wait "$api" || true; fi
  pg_ctl -D "$PGDATA" -m fast -w stop
}
pg_ctl -D "$PGDATA" -o "-h 127.0.0.1 -k /tmp -p 25488 -c max_prepared_transactions=64" -w start
trap stop EXIT
trap 'exit 0' TERM INT
if [[ ! -e "$storage/initialized" ]]; then
  if [[ "$(psql -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='la_template'")" != 1 ]]; then
    createdb la_template
  fi
  (export PATH="$PWD/engine/bin:$PATH"; source ./template.sh)
fi
psql -d la_template -Atc 'SELECT 1 FROM company_company LIMIT 1' | grep -qx 1
unset PGPASSWORD
python -B serve.py &
api=$!
wait "$api"
