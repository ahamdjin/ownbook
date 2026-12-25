#!/bin/sh
set -eu
cd "$(dirname "$0")"
here=$PWD
mkdir -p work/home work/suites
dir=$(mktemp -d "$here/work/suites/beancount.XXXXXX")
git -C ../upstream/beancount archive HEAD | tar xf - -C "$dir"
cp .envs/beancount/lib/python3.13/site-packages/beancount/parser/_parser*.so "$dir/beancount/parser/"
cd "$dir"
env -i HOME="$here/work/home" PATH="$here/.envs/beancount/bin:$here/work/gpg-tools/env/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" PYTHONDONTWRITEBYTECODE=1 "$here/.envs/beancount/bin/python" -B -m pytest -q --tb=short -p no:cacheprovider beancount
