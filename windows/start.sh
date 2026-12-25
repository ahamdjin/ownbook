# Executed as the unprivileged ownbook user.
set -euo pipefail
umask 077
cd "$HOME/releases/$1"
export PATH="$PWD/python/bin:$PWD/node/bin:/usr/bin:/bin"
export LA_PREFIX=ownbook-preview LA_DOCKER_CONTEXT=default
export DOCKER_CONFIG="$HOME/.ownbook-docker"
unset DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS_VERIFY DOCKER_CERT_PATH
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 NO_PROXY=localhost,127.0.0.1
export LANG=C.UTF-8 YARN_ENABLE_TELEMETRY=0
trap 'echo "ERROR Setup stopped. Check free space, WSL and internet access, then reopen OwnBook."' ERR
mkdir -p "$DOCKER_CONFIG"
exec 9>"$HOME/setup.lock"
flock -n 9 || { echo 'ERROR OwnBook is already open.'; exit 1; }
docker compose version >/dev/null
engine_id=$(docker info --format '{{.ID}}')
test -n "$engine_id"
if [[ -e data/engine-id ]]; then
  if [[ $(cat data/engine-id) != "$engine_id" ]]; then
    echo 'ERROR The original local Docker engine is missing. Restore it to reopen your books.'
    exit 1
  fi
else
  test ! -e data/primary-book
  printf '%s' "$engine_id" > data/engine-id
fi
if [[ ! -f .configured ]]; then
  echo 'STATUS Preparing Python and the accounting engine…'
  /usr/bin/python3 -m venv bootstrap
  echo 'uv==0.11.1 --hash=sha256:41ccc438dbb905240a3630265feb25be1bda61656ec7c32682a83648a686f4aa' > uv.txt
  bootstrap/bin/pip install --require-hashes --only-binary=:all: -r uv.txt
  bootstrap/bin/uv python install 3.13.12
  for env in python engine; do
    if [[ "$env" == python ]]; then deps=application; else deps=engine; fi
    if [[ ! -x "$env/bin/python" ]]; then bootstrap/bin/uv venv --python 3.13.12 "$env"; fi
    bootstrap/bin/uv pip install --python "$env/bin/python" --no-build --require-hashes -r "$deps.lock"
    bootstrap/bin/uv pip check --python "$env/bin/python"
  done
  echo 'STATUS Preparing the workspace tools…'
  curl -fsSL --retry 3 https://nodejs.org/dist/v24.14.0/node-v24.14.0-linux-x64.tar.xz -o node.tar.xz
  echo '41cd79bb7877c81605a9e68ec4c91547774f46a40c67a17e34d7179ef11729df  node.tar.xz' | sha256sum -c -
  mkdir -p node yarn
  tar -xJf node.tar.xz --strip-components=1 -C node
  curl -fsSL --retry 3 https://registry.npmjs.org/@yarnpkg/cli-dist/-/cli-dist-4.18.1.tgz -o yarn.tgz
  echo "$(echo 'EH+A4TxAtBWXKE0DGQxW9Bo9crXHLJ73mfxjTQJuv8XonNWWTpei8BQ5JjczHJNU9GROTycwMFn8iOvRIZXUcA==' | base64 -d | od -An -tx1 -v | tr -d ' \n')  yarn.tgz" | sha512sum -c -
  tar -xzf yarn.tgz --strip-components=1 -C yarn
  (cd twenty && node ../yarn/bin/yarn.js install --immutable)
  test -x twenty/node_modules/.bin/twenty
  touch .configured
fi
exec python/bin/python -Bu first_run.py
