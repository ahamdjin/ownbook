#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$PWD/../.envs/tryton/bin:$PATH"
unset TRYTOND_CONFIG
export DB_NAME=:memory: TRYTOND_DATABASE_URI=sqlite:// DB_CACHE="$PWD/../work/tryton/test-cache"
core="account account_invoice account_statement account_payment account_invoice_correction account_invoice_history"
extended="sale purchase account_asset account_dunning account_invoice_stock account_statement_rule"
case "${1:-all}" in
 core) modules=$core;;
 extended) modules=$extended;;
 all) modules="$core $extended";;
 *) exit 2;;
esac
set --
for module in $modules; do
 set -- "$@" "trytond.modules.$module.tests.test_scenario"
done
python -B -m unittest -v "$@"
