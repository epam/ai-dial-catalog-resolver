#!/usr/bin/env bash
# Re-export the Terraform provider schema used by tests/fixtures.
#
#   tests/refresh_provider_schema.sh [PROVIDER_VERSION]
#
# Installs the provider at an exact version in a scratch workspace, runs
# `terraform providers schema -json`, and writes
#   $OUT_DIR/provider-schema.json       the export, pretty-printed, otherwise unmodified
#   $OUT_DIR/provider-schema.meta.json  provider source, resolved version, terraform version
# OUT_DIR defaults to tests/fixtures. Without an argument the version is read from
# the meta file, so a refresh with no argument reproduces the recorded one.
# Needs terraform, jq and network access to the registry.
set -euo pipefail

SOURCE="${PROVIDER_SOURCE:-epam/aidial}"
OUT_DIR="${OUT_DIR:-$(cd "$(dirname "$0")" && pwd)/fixtures}"
META="$OUT_DIR/provider-schema.meta.json"

VERSION="${1:-}"
if [[ -z "$VERSION" && -f "$META" ]]; then
  VERSION="$(jq -r '.provider.version // empty' "$META")"
fi
if [[ -z "$VERSION" ]]; then
  echo "usage: $0 PROVIDER_VERSION (no recorded version in $META)" >&2
  exit 2
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

cat > "$WORK/main.tf" <<TF
terraform {
  required_providers {
    aidial = {
      source  = "$SOURCE"
      version = "= $VERSION"
    }
  }
}
TF

terraform -chdir="$WORK" init -backend=false -input=false >/dev/null

# Record what was actually installed, not what was asked for.
RESOLVED="$(sed -n 's/^  version *= *"\(.*\)"/\1/p' "$WORK/.terraform.lock.hcl" | head -n1)"
if [[ "$RESOLVED" != "$VERSION" ]]; then
  echo "resolved provider version '$RESOLVED' differs from requested '$VERSION'" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
terraform -chdir="$WORK" providers schema -json | jq . > "$OUT_DIR/provider-schema.json"

jq -n \
  --arg source "registry.terraform.io/$SOURCE" \
  --arg version "$RESOLVED" \
  --arg tf "$(terraform version -json | jq -r .terraform_version)" \
  '{provider: {source: $source, version: $version}, terraform: $tf}' > "$META"

echo "wrote $OUT_DIR/provider-schema.json ($SOURCE $RESOLVED)"
