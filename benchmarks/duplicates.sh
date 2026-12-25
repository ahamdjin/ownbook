#!/bin/sh
set -eu
cd "$(dirname "$0")"
for name in python-accounting django-ledger beancount; do
  ".envs/$name/bin/python" -B bench.py "$name" 10 "${1:-duplicate}-$name" --duplicate
done
