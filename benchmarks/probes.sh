#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p work/home results
probe() {
  src="$PWD/../upstream/$1"
  if [ "$1" = beancount ]; then src=""; fi
  env -i HOME="$PWD/work/home" PATH="/usr/bin:/bin" PYTHONPATH="$src" "$PWD/.envs/$1/bin/python" -B "probes/$2.py" >"results/$2.log" 2>&1 || { tail -c 900 "results/$2.log"; exit 1; }
  tail -c 1200 "results/$2.log"
}
probe python-accounting patest
probe python-accounting outer
probe django-ledger dtest
probe beancount bean
