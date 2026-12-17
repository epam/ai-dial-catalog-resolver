#!/bin/sh
# Start a throwaway Core + Valkey on the Docker daemon in DOCKER_HOST, with
# JWT verification on (see settings.json.template), and wait until it answers.
# Needs the variables prepare.sh needs. Core is published on port 8081 of the
# daemon's host. Plain `docker` commands only: no compose, no bind mounts, so it
# works against a Docker-in-Docker service.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
version=$("$here/prepare.sh")
docker build --quiet --build-arg "CORE_VERSION=$version" -t dial-core-ci "$here"
docker network create dial-ci
docker run -d --name valkey --network dial-ci ghcr.io/valkey-io/valkey:9 \
  valkey-server --requirepass phu6Kaele2eih0ah --protected-mode no \
  --cluster-enabled no --stop-writes-on-bgsave-error no --replica-read-only no
docker run -d --name core --network dial-ci -p 8081:8080 \
  -e AIDIAL_SETTINGS=/opt/settings/settings.json \
  -e JAVA_OPTS=-Dgflog.config=/opt/settings/gflog.xml \
  -e LOG_DIR=/app/log -e STORAGE_DIR=/app/data \
  -e 'aidial.config.files=["/opt/config/config.json"]' \
  -e 'aidial.storage.overrides={ "jclouds.filesystem.basedir": "data" }' \
  -e aidial.encryption.secret=kaja1gafohph2Ies \
  -e aidial.encryption.key=ejuyae2yei3oS6ro \
  -e aidial.redis.singleServerConfig.address=redis://valkey:6379 \
  -e aidial.redis.singleServerConfig.password=phu6Kaele2eih0ah \
  -e aidial.storage.provider=filesystem -e aidial.storage.prefix=core \
  -e aidial.storage.bucket=dial -e aidial.storage.createBucket=true \
  -e AIDIAL_LOG_LEVEL=DEBUG \
  dial-core-ci

host=$(printf '%s' "${DOCKER_HOST:-tcp://localhost:2375}" | sed -e 's|^[a-z]*://||' -e 's|:[0-9]*$||')
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null "http://$host:8081/health"; then
    echo "Core is up at http://$host:8081"
    exit 0
  fi
  sleep 2
done
echo "Core did not come up" >&2
docker logs core >&2 || true
exit 1
