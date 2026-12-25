#!/bin/sh
set -eu
cd "$(dirname "$0")"
here=$PWD
sh check-sources.sh
mkdir -p work/home work/suites
run_suite(){
  n=$1; shift
  python="$here/.envs/$n/bin/python"
  dir=$(mktemp -d "$here/work/suites/$n.XXXXXX")
  mkdir -p "$dir"
  git -C "../upstream/$n" archive HEAD | tar xf - -C "$dir"
  rc=0
  (cd "$dir"; env -i HOME="$here/work/home" PATH="$(dirname "$python"):/usr/bin:/bin" PYTHON_ACCOUNTING_TEST_DATABASE_URL=sqlite:// PYTHONDONTWRITEBYTECODE=1 "$python" "$@") > "work/$n-suite.log" 2>&1 || rc=$?
  echo "$n exit $rc"; tail -c 450 "work/$n-suite.log"
  return "$rc"
}
status=0
run_suite python-accounting -m pytest -q --tb=short tests || status=1
run_suite django-ledger manage.py test django_ledger.tests --verbosity 1 --noinput || status=1
sh bean-suite.sh >work/beancount-gpg.log 2>&1 || status=1
tail -c 320 work/beancount-gpg.log
exit "$status"
