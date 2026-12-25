#!/bin/sh
# Isolated local PostgreSQL cluster for the accounting engine.
set -eu
umask 077
unset TRYTOND_DATABASE_URI TRYTOND_DATABASE__URI TRYTOND_DATABASE__PATH
cd "$(dirname "$0")/.."
export PATH="$PWD/data/tryton/venv/bin:$HOME/.local/bin:$PATH"
storage="$PWD/data/tryton"
mkdir -p "$storage"
db=ledgerarchive-accounting-pg
docker_local() { docker --context colima-ledgerarchive "$@"; }
case "${1:-start}" in
  stop) docker_local stop "$db"; exit;;
  start) ;;
  *) echo "Expected start or stop"; exit 1;;
esac
if [ ! -x "$storage/venv/bin/trytond-admin" ]; then
  uv venv --python .venv/bin/python "$storage/venv"
  uv pip install --python "$storage/venv/bin/python" -r benchmarks/tryton/requirements.lock
fi
if [ ! -s "$storage/tryton.conf" ]; then
  python -B - "$storage" <<'PY'
import secrets, sys
from pathlib import Path
d=Path(sys.argv[1])
password=secrets.token_hex(24)
for filename,data in [
 ('pg.env', f'POSTGRES_PASSWORD={password}\nPOSTGRES_DB=la_template\nPOSTGRES_USER=tryton\n'),
 ('admin.pass',secrets.token_urlsafe(36)+'\n'),
 ('tryton.conf', f'[database]\nuri=postgresql://tryton:{password}@127.0.0.1:15488/\npath={d.resolve()}\nlist=False\n[web]\nlisten=127.0.0.1:18488\n[email]\nuri=\n')]:
    with (d/filename).open('x') as f: f.write(data)
PY
fi
if docker_local container inspect "$db" >/dev/null 2>&1; then
  docker_local start "$db" >/dev/null
else
  docker_local run --detach --pull never --name "$db" --env-file "$storage/pg.env" \
    --publish 127.0.0.1:15488:5432 --mount type=volume,src=ledgerarchive-accounting-pg-data,dst=/var/lib/postgresql/data postgres:16-alpine -c max_prepared_transactions=64 >/dev/null
fi
export TRYTOND_CONFIG="$storage/tryton.conf" TRYTONPASSFILE="$storage/admin.pass"
python -B - <<'PY'
import socket,time
for _ in range(60):
    try:
        with socket.create_connection(('127.0.0.1',15488),timeout=1):
            break
    except OSError:
        time.sleep(.5)
else: raise SystemExit("PostgreSQL port unavailable")
PY
for i in $(seq 1 35); do
  if docker_local exec "$db" pg_isready -h 127.0.0.1 -d la_template -U tryton >/dev/null; then break; fi
  sleep 1
done
if [ ! -e "$storage/initialized" ]; then
  trytond-admin -d la_template --all -p --email la_template@example.invalid >"$storage/init.log" 2>&1
  trytond-admin -d la_template --email la_template@example.invalid --activate-dependencies -u account_invoice account_statement account_payment account_invoice_history account_invoice_correction account_dunning account_asset account_statement_rule >>"$storage/init.log" 2>&1
  python -B tryton_engine/template.py >>"$storage/init.log" 2>&1
  touch "$storage/initialized"
fi
echo 'Tryton PostgreSQL ready'
