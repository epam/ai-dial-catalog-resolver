#!/usr/bin/env bash
# Start, stop or locate the local DIAL Core (+ Valkey) of dial-core/docker-compose.yml.
#
#   dial-core/core.sh up      start (or recreate, after an image tag change) and wait for it
#   dial-core/core.sh down    stop and remove the containers; ./core-data is kept
#   dial-core/core.sh url     print the Core base URL
#
# Run `up` and `down` on the host: the devcontainer has no docker CLI. Inside the
# devcontainer, with no Docker daemon reachable, `up` only waits for the Core the host
# runs (`down` does nothing) and `url` prints where the devcontainer reaches it:
# http://host.docker.internal:<port>, mapped by `runArgs` in devcontainer.json (rebuild
# the devcontainer once after pulling that change), else the container's default gateway.
#
# Env: CORE_URL   an external Core (skips docker; `up` only waits for it)
#      CORE_PORT  host port, default 8081
#      CORE_BIND  publish address, default 0.0.0.0 so the devcontainer can reach it; use
#                 127.0.0.1 to keep Core local when you only use it from the host
#      CORE_WAIT  seconds to wait for Core, default 120
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export CORE_PORT="${CORE_PORT:-8081}"
export CORE_BIND="${CORE_BIND:-0.0.0.0}"
compose=(docker compose -f "$HERE/docker-compose.yml")
TAG="$(sed -n 's|^ *image: *ghcr\.io/epam/ai-dial-core:\(.*\)|\1|p' "$HERE/docker-compose.yml" | head -n1)"

# The host as seen from inside a container.
container_host_gateway() {
  if getent hosts host.docker.internal >/dev/null 2>&1; then
    echo host.docker.internal
    return
  fi
  # Not mapped (devcontainer not rebuilt yet): the default route's gateway.
  hex="$(awk '$2=="00000000" {print $3; exit}' /proc/net/route 2>/dev/null || true)"
  if [ -n "$hex" ]; then
    printf '%d.%d.%d.%d\n' "0x${hex:6:2}" "0x${hex:4:2}" "0x${hex:2:2}" "0x${hex:0:2}"
  else
    echo host.docker.internal
  fi
}

external="${CORE_URL:-}"
if [ -z "$external" ] && ! docker info >/dev/null 2>&1; then
  external="http://$(container_host_gateway):${CORE_PORT}"
fi
url="${external:-http://localhost:${CORE_PORT}}"
url="${url%/}"

wait_ready() {
  deadline=$((SECONDS + ${CORE_WAIT:-120}))
  # Any HTTP answer counts: newer Core versions answer /health with 401 without a key.
  until [ "$(curl -s -o /dev/null -w '%{http_code}' "$url/health" 2>/dev/null)" != "000" ]; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      echo "DIAL Core did not answer at $url within ${CORE_WAIT:-120}s" >&2
      return 1
    fi
    sleep 2
  done
}

case "${1:-}" in
  up)
    if [ -n "$external" ]; then
      wait_ready || { echo "Start it on the host with: dial-core/core.sh up" >&2; exit 1; }
    else
      "${compose[@]}" up -d valkey core
      wait_ready || { "${compose[@]}" logs --tail 100 core >&2 || true; exit 1; }
    fi
    running="$(curl -fsS -m 5 "$url/version" 2>/dev/null || true)"
    echo "DIAL Core ${running:-?} at $url"
    if [ -n "$running" ] && [ "$running" != "$TAG" ]; then
      echo "warning: running version $running differs from the pinned $TAG;" \
        "run 'dial-core/core.sh up' on the host to recreate Core" >&2
    fi
    ;;
  down)
    if [ -n "$external" ]; then
      echo "External DIAL Core at $url left running"
      exit 0
    fi
    "${compose[@]}" down
    ;;
  url)
    echo "$url"
    ;;
  *)
    echo "usage: $0 up|down|url" >&2
    exit 2
    ;;
esac
