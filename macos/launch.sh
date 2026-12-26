#!/bin/bash
# Launch only the designated local Docker context. Do not inherit API credentials.
set -eu
umask 077
# Reserve the command pipe for the launcher, including during first setup.
exec 3<&0 </dev/null
resources="$(cd "$(dirname "$0")" && pwd)"
base="$HOME/Library/Application Support/OwnBook Mac"
legacy="$HOME/Library/Application Support/LedgerArchive Mac"
if [[ ! -d "$base" && -d "$legacy" ]]; then base="$legacy"; fi
mkdir -p "$base/data"
exec 2>>"$base/launch.log"
product=ownbook
if [[ "$base" == "$legacy" ]]; then product=ledgerarchive; fi
prefix=$product-preview
# Separate only the untouched, one-book 0.1.0 sample. Existing user books stay put.
previous=false
if [[ "${1:-}" == "--previous" ]]; then previous=true; shift; fi
use_blank=false
if [[ -f "$base/clean/data/docker-context" ]]; then
  use_blank=true
elif [[ -s "$base/data/primary-book" ]]; then
  key="$(cat "$base/data/primary-book")"
  books=("$base/data/workspaces/"*.sqlite)
  if [[ "${#books[@]}" == 1 && "$key" =~ ^[a-f0-9]{32}$ && -f "$base/data/workspaces/$key.sqlite" ]]; then
    demo="$(/usr/bin/sqlite3 -readonly "$base/data/workspaces/$key.sqlite" "SELECT count(*) FROM company WHERE sample=1 AND version=0 AND source IS NULL AND name='Northstar Studio'" || true)"
    if [[ "$demo" == 1 ]]; then use_blank=true; fi
  fi
fi
if [[ "$previous" == false && "$use_blank" == true ]]; then
  prefix=$product-blank
  base="$base/clean"
  mkdir -p "$base/data"
fi
export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_CONFIG DOCKER_TLS_VERIFY DOCKER_CERT_PATH
status() { printf 'STATUS %s\n' "$1"; }
fail() { printf 'ERROR %s\n' "$1"; exit 1; }
version="$(cat "$resources/version")"
[[ "$version" =~ ^[0-9a-f]{64}$ ]] || fail 'This copy is incomplete. Reinstall OwnBook.'
root="$base/$version"
if [[ ! -d "$root" ]]; then
  status 'Checking the downloaded app…'
  actual="$(shasum -a 256 "$resources/runtime.tar.gz" | cut -d' ' -f1)"
  [[ "$actual" == "$version" ]] || fail 'The local runtime is damaged. Reinstall OwnBook.'
  status 'Unpacking OwnBook on this Mac…'
  tmp="$(mktemp -d "$base/install.XXXXXX")"
  tar -xzf "$resources/runtime.tar.gz" -C "$tmp" || fail 'Could not unpack the app. Check free space.'
  printf "home = %s/python/bin\ninclude-system-site-packages = false\n" "$root" > "$tmp/engine/pyvenv.cfg"
  ln -s ../data "$tmp/data"
  mv "$tmp" "$root"
fi
export PATH="$root/tools/bin:$PATH"
export DOCKER_CONFIG="$root/tools/docker-config"
unset COLIMA_HOME LIMA_HOME DOCKER_API_VERSION DOCKER_TLS DOCKER_MACHINE_NAME
status 'Checking local services…'
desktop=''
for app in /Applications/Docker.app "$HOME/Applications/Docker.app"; do
  if [[ -d "$app" ]]; then desktop="$app"; break; fi
done
desktop_socket="$HOME/.docker/run/docker.sock"
if [[ ! -S "$desktop_socket" ]]; then
  host="$(docker --config "$HOME/.docker" context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' 2>/dev/null || true)"
  case "$host" in unix:///*) desktop_socket="${host#unix://}";; esac
fi
ready() {
  [[ -S "$1" ]] && docker --host "unix://$1" info >/dev/null 2>&1
}
marker="$base/data/docker-context"
if [[ -f "$marker" ]]; then
  context="$(cat "$marker")"
elif [[ -e "$base/data/primary-book" || -e "$base/data/tryton/pg.env" ]]; then
  fail 'The saved environment setting is missing. Restore the original OwnBook data folder.'
elif [[ -n "$desktop" ]] || ready "$desktop_socket"; then
  context=desktop-linux
else
  context=colima-$product-mac
fi
case "$context" in
  desktop-linux)
    socket="$desktop_socket"
    if ! ready "$socket"; then
      [[ -n "$desktop" ]] || fail 'Your books use Docker Desktop. Reopen Docker Desktop and retry.'
      status 'Starting Docker Desktop. Finish its setup if prompted…'
      /usr/bin/open "$desktop" || fail 'Open Docker Desktop and retry.'
      for _ in {1..60}; do
        if ready "$socket"; then break; fi
        if [[ "${1:-}" == --check ]]; then
          sleep 2
        elif IFS= read -r -t 2 command <&3; then
          if [[ "$command" == stop ]]; then exit 0; fi
        elif [[ "$?" == 1 ]]; then
          exit 0
        fi
      done
    fi ;;
  colima-ownbook-mac|colima-ledgerarchive-mac)
    major="$(/usr/bin/sw_vers -productVersion | cut -d. -f1)"
    [[ "$major" -ge 15 ]] || fail 'The built-in environment needs macOS 15 or newer. New installations on macOS 14 need Docker Desktop.'
    profile="${context#colima-}"
    socket="$HOME/.colima/$profile/docker.sock"
    if ! ready "$socket"; then
      if [[ ! -d "$HOME/.colima/_lima/$context" ]]; then
        [[ ! -e "$base/data/primary-book" ]] || fail 'Your local environment is missing. Restore the original Colima profile to reopen your books.'
        status 'Downloading the local environment for first use…'
      else
        status 'Starting your local environment…'
      fi
      if "$root/python/bin/python3.13" -IB "$root/startup_control.py" "${1:-launch}" \
        colima start "$profile" --activate=false --mount none --cpu 3 --memory 5 --disk 12 --vm-type vz --runtime docker <&3 3<&- >&2; then
        :
      else
        code=$?
        if [[ "$code" == 125 ]]; then exit 0; fi
        fail 'Could not start the local environment. Check your connection and free space, then retry.'
      fi
    fi ;;
  *) fail 'Unknown saved environment. Restore the original OwnBook configuration.' ;;
esac
ready "$socket" || fail 'The local environment is still unavailable. Retry when it finishes starting.'
if docker context inspect "$context" >/dev/null 2>&1; then
  action=update
else
  action=create
fi
docker context "$action" "$context" --docker "host=unix://$socket" >/dev/null || fail 'Could not connect to the local environment.'
docker --context "$context" compose version >/dev/null || fail 'The bundled tools are incomplete. Reinstall OwnBook.'
if [[ ! -f "$marker" ]]; then
  printf '%s' "$context" > "$marker.tmp"
  mv "$marker.tmp" "$marker"
fi
cd "$root"
export PATH="$root/python/bin:$PATH"
exec /usr/bin/env -i DOCKER_CONFIG="$DOCKER_CONFIG" HOME="$HOME" PATH="$PATH" TMPDIR="${TMPDIR:-/tmp}" LANG=en_US.UTF-8 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 NO_PROXY=localhost,127.0.0.1 LA_PREFIX="$prefix" LA_DOCKER_CONTEXT="$context" "$root/python/bin/python3.13" -Bu first_run.py "$@" <&3 3<&-
