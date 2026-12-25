#!/bin/sh
# Dedicated trial only. No connection to any Twenty database.
set -eu
umask 077
unset TRYTOND_DATABASE_URI TRYTOND_DATABASE__URI TRYTOND_DATABASE__PATH
cd "$(dirname "$0")"
export PATH="$PWD/../.envs/tryton/bin:$PATH"
storage="$PWD/../work/tryton"
mkdir -p "$storage"
db=ledgerarchive-tryton-lts
docker_local() { docker --context colima-ledgerarchive "$@"; }
case "${1:-start}" in
  stop) docker_local stop "$db"; exit;;
  start) ;;
  *) echo "Expected start or stop"; exit 1;;
esac
if [ ! -s "$storage/tryton.conf" ]; then
  python -B - "$storage" <<'PY'
import secrets, sys
from pathlib import Path
d=Path(sys.argv[1])
password=secrets.token_hex(24)
for filename,data in [
 ('pg.env', f'POSTGRES_PASSWORD={password}\nPOSTGRES_DB=trial\nPOSTGRES_USER=tryton\n'),
 ('admin.pass',secrets.token_urlsafe(36)+'\n'),
 ('tryton.conf', f'[database]\nuri=postgresql://tryton:{password}@127.0.0.1:15487/\npath={d.resolve()}\nlist=False\n[web]\nlisten=127.0.0.1:18487\n[email]\nuri=\n')]:
    with (d/filename).open('x') as f: f.write(data)
PY
fi
if docker_local container inspect "$db" >/dev/null 2>&1; then
  docker_local start "$db" >/dev/null
else
  docker_local run --detach --pull never --name "$db" --env-file "$storage/pg.env" \
    --publish 127.0.0.1:15487:5432 --mount type=volume,src=ledgerarchive-tryton-lts-data,dst=/var/lib/postgresql/data postgres:16-alpine >/dev/null
fi
export TRYTOND_CONFIG="$storage/tryton.conf" TRYTONPASSFILE="$storage/admin.pass"
python -B - <<'PY'
import socket,time
for _ in range(60):
    try:
        with socket.create_connection(('127.0.0.1',15487),timeout=1):
            break
    except OSError:
        time.sleep(.5)
else: raise SystemExit("PostgreSQL port unavailable")
PY
for i in $(seq 1 35); do
  if docker_local exec "$db" pg_isready -h 127.0.0.1 -d trial -U tryton >/dev/null; then break; fi
  sleep 1
done
if [ ! -e "$storage/initialized" ]; then
  trytond-admin -d trial --all -p --email trial@example.invalid >"$storage/init.log" 2>&1
  trytond-admin -d trial --email trial@example.invalid --activate-dependencies -u account_invoice account_statement account_payment account_invoice_history account_invoice_correction account_dunning account_credit_limit account_asset account_invoice_stock sale purchase >>"$storage/init.log" 2>&1
  touch "$storage/initialized"
fi
echo 'Tryton database ready'
