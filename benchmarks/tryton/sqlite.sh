#!/bin/sh
set -eu
umask 077
unset TRYTOND_DATABASE_URI TRYTOND_DATABASE__URI TRYTOND_DATABASE__PATH
cd "$(dirname "$0")"
export PATH="$PWD/../.envs/tryton/bin:$PATH"
storage="$PWD/../work/tryton"
mkdir -p "$storage"
export TRYTOND_CONFIG="$storage/sqlite.conf" TRYTONPASSFILE="$storage/sqlite.pass"
if [ ! -s "$TRYTOND_CONFIG" ]; then
  python -B -c "import secrets;print(secrets.token_urlsafe(36))" > "$TRYTONPASSFILE"
  printf '[database]\nuri=sqlite://\npath=%s\nlist=False\n[email]\nuri=\n' "$storage" > "$TRYTOND_CONFIG"
fi
if [ ! -e "$storage/sqlite-ready" ]; then
  touch "$storage/trial.sqlite"
  trytond-admin -d trial --all -p --email trial@example.invalid >"$storage/sqlite.log" 2>&1
  trytond-admin -d trial --email trial@example.invalid --activate-dependencies -u account_invoice account_statement account_payment account_invoice_history account_invoice_correction account_dunning account_credit_limit account_asset account_invoice_stock sale purchase >>"$storage/sqlite.log" 2>&1
  touch "$storage/sqlite-ready"
fi
