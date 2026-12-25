#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "$1" in python-accounting|django-ledger|beancount) ;; *) exit 2 ;; esac
exec .envs/"$1"/bin/python -B bench.py "$1" "$2" "$3"
