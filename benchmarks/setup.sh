#!/bin/sh
set -eu
cd "$(dirname "$0")"
sh check-sources.sh
mkdir -p work/home results .envs
for name in python-accounting django-ledger beancount; do
  envdir="$PWD/.envs/$name"
  if [ ! -x "$envdir/bin/python" ]; then
    uv venv --python 3.13.12 "$envdir"
  fi
  uv pip install --python "$envdir/bin/python" -r "$name.txt"
done
src=$(mktemp -d "$PWD/work/beansrc.XXXXXX")
git -C ../upstream/beancount archive HEAD | tar xf - -C "$src"
uv pip install --python .envs/beancount/bin/python --no-deps "$src"
