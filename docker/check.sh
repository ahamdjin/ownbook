#!/usr/bin/env bash
# Only run in an ephemeral CI runner. Never reuse an existing Compose project.
set -euo pipefail
: "${OWNBOOK_IMAGE:?Set the exact image to check}"
[[ "${GITHUB_ACTIONS:-}" == true && -n "${RUNNER_TEMP:-}" ]]
name="ob-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}-${GITHUB_JOB}-${RANDOM}"
snapshot="$RUNNER_TEMP/$name.json"
compose=(docker compose --project-name "$name" -f docker/compose.yaml)
trap '"${compose[@]}" down' EXIT
for mode in create verify; do
  "${compose[@]}" up -d --force-recreate --pull never --wait --wait-timeout 360 ||
    { "${compose[@]}" logs --tail 30; exit 1; }
  python3 docker/smoke.py "$mode" "$snapshot"
done
