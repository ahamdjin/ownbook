#!/bin/sh
set -eu
cd "$(dirname "$0")"
while read -r repo hash; do
  test "$(git -C "../$repo" rev-parse HEAD)" = "$hash"
  test "$(git -C "../$repo" rev-parse --is-shallow-repository)" = false
  test -z "$(git -C "../$repo" status --porcelain --untracked-files=all)"
  echo "$repo $hash clean full-history $(git -C "../$repo" rev-list --count HEAD) commits"
done < engines.lock
