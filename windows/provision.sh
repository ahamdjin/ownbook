# Executed as root only inside the private WSL distribution.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive
if ! id ownbook >/dev/null 2>&1; then
  useradd -m -s /bin/bash ownbook
  chmod 700 /home/ownbook
fi
if [[ ! -f /var/lib/ownbook-provisioned ]]; then
  echo 'Installing local runtime packages in Ubuntu...'
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends ca-certificates curl xz-utils python3-venv git
  if docker --host unix:///var/run/docker.sock info >/dev/null 2>&1 && docker compose version >/dev/null; then
    touch /var/lib/ownbook-integrated
  else
    apt-get install -y -qq --no-install-recommends docker.io docker-compose-v2
  fi
  if getent group docker >/dev/null; then usermod -aG docker ownbook; fi
  touch /var/lib/ownbook-provisioned
fi
if ! docker --host unix:///var/run/docker.sock info >/dev/null 2>&1; then
  if [[ -e /var/lib/ownbook-integrated ]]; then
    echo 'Start Docker Desktop and check WSL integration for OwnBook-Preview.' >&2
    exit 1
  fi
  service docker start
  for i in {1..45}; do
    if docker --host unix:///var/run/docker.sock info >/dev/null 2>&1; then break; fi
    sleep 1
  done
fi
docker --host unix:///var/run/docker.sock info >/dev/null
