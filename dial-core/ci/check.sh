#!/bin/sh
# Read the applied resources back and check that Core really verifies tokens.
# Needs CORE_URL, DIAL_ID_TOKEN (valid) and DIAL_ID_TOKEN_WRONG_AUD (a token
# for another audience). Never traces: the tokens must stay out of the log.
set -eu
fail=0

status() { # status <path> [token]
  if [ -n "${2:-}" ]; then
    curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $2" "$CORE_URL$1"
  else
    curl -sS -o /dev/null -w '%{http_code}' "$CORE_URL$1"
  fi
}

expect() { # expect <description> <wanted> <got>
  if [ "$2" = "$3" ]; then
    echo "ok: $1 -> $3"
  else
    echo "FAIL: $1 -> $3, wanted $2"
    fail=1
  fi
}

for path in /v1/roles/platform/ci-user /v1/models/platform/dial.alpha.chat /v1/routes/platform/ci-health /v1/applications/platform/ci-app; do
  expect "read $path with the valid token" 200 "$(status "$path" "$DIAL_ID_TOKEN")"
done
expect "read without a token" 401 "$(status /v1/roles/platform/ci-user)"
expect "read with a wrong-audience token" 401 "$(status /v1/roles/platform/ci-user "$DIAL_ID_TOKEN_WRONG_AUD")"
exit "$fail"
