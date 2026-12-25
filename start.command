#!/bin/zsh
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ ! -x .venv/bin/python || ! -f web/dist/app.js || ! -f data/twenty.env ]]; then
  echo "Complete the local setup in WORKSPACE.md and twenty/README.md first."
  exit 1
fi
ledger=http://127.0.0.1:8317
crm=http://127.0.0.1:8325
open_workspace() {
  .venv/bin/python -B twenty/launch.py
}
ready() {
  curl --noproxy '*' -fsS --max-time 2 "$ledger/twenty/overview" 2>/dev/null | grep -q 'OwnBook · Local books'
}
if ! colima status --profile ledgerarchive >/dev/null 2>&1; then
  colima start ledgerarchive --activate=false --mount none --cpu 3 --memory 5 --disk 12 --vm-type vz --runtime docker
fi
sh tryton_engine/start.sh
twenty/compose up -d --wait --wait-timeout 240
curl --noproxy '*' -fsS --max-time 5 "$crm/healthz" >/dev/null
if [[ "${1:-}" == "--check" ]]; then
  ready && echo "OwnBook is ready." || exit 1
  exit 0
fi
if [[ -f data/twenty-ledger.key ]]; then
  .venv/bin/python -B ledger_views.py || echo "Unable to refresh OwnBook views. The local books are still available."
fi
if ready; then
  open_workspace
  exit
fi
(
  for i in {1..100}; do
    if ready; then
      open_workspace
      exit
    fi
    sleep 0.25
  done
  echo "The local ledger did not start. See WORKSPACE.md."
) &
exec .venv/bin/python -B app.py
