#!/bin/sh
# Render the CI Core settings into dial-core/ci/rendered/ and print the Core
# version to build on. Needs GITHUB_REPOSITORY_PATH (owner/repo, the only
# repository whose tokens get admin rights) and AUDIENCE.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
: "${GITHUB_REPOSITORY_PATH:?}" "${AUDIENCE:?}"
mkdir -p "$here/rendered"
sed -e "s|@GITHUB_REPOSITORY_PATH@|$GITHUB_REPOSITORY_PATH|g" \
    -e "s|@AUDIENCE@|$AUDIENCE|g" \
    "$here/settings.json.template" >"$here/rendered/settings.json"
cp "$here/../settings/gflog.xml" "$here/rendered/gflog.xml"
sed -n 's|.*epam/ai-dial-core:\([^[:space:]]*\).*|\1|p' "$here/../docker-compose.yml"
