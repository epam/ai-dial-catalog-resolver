## Why

In GitLab CI the natural credential for fetching a catalog from the same instance is the job's own `CI_JOB_TOKEN`. GitLab accepts it over HTTPS git only with the username `gitlab-ci-token`, but the resolver always sends `x-access-token`, so the clone fails with `HTTPUnauthorized`. The internal resolver this one replaces already handled this.

## What Changes

- When fetching a git catalog, if the token's value equals the `CI_JOB_TOKEN` environment variable, send it as HTTP Basic credentials with the username `gitlab-ci-token`. Any other token keeps `x-access-token`.
- Detection compares values, not variable names, so it works for `CATALOG_TOKEN`, a custom `catalog.tokenEnv`, or `tokenEnv: CI_JOB_TOKEN`.
- No new config key. `CI_JOB_TOKEN` is never used on its own: an unset token variable stays anonymous.
- Out of scope: archive downloads (GitLab job tokens need a `JOB-TOKEN` header there; stays a documented gap), a configurable username, token-format sniffing.

## Capabilities

### Modified Capabilities
- `catalog-source`: the "Token username for git" requirement gains the job-token username.

## Impact

- `catalog_source.py` (`_git_username`), `tests/test_catalog_source.py`, README (Authentication, Known gaps), `docs/ARCHITECTURE.md`.
- No new dependency or runtime module.
