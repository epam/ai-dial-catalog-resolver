# Proposal

## Why

The suite only resolves a synthetic catalog, so schema or pipeline breakage on the published
`epam/ai-dial-resource-catalog` (the resolver's default catalog) goes unnoticed until a consumer hits it.
The resolver should be checked against those real resources with `validate: error`.

## What Changes

- Add an opt-in pytest marker `real_catalog` and a test module that fetches the public catalog's
  `development` branch over HTTPS with the resolver's own fetcher, then runs the catalog's own
  `ci/resolve.yaml` through `main()` to `json`, `yaml` and `tf.json`.
- The default suite deselects the marker (`addopts = -m "not real_catalog"`), so `make test` and the
  shared PR workflow stay offline.
- Add `.github/workflows/catalog-validation.yml`: runs on `pull_request`, a daily `schedule` and
  `workflow_dispatch` (input `ref`, default `development`); not a required check, no `continue-on-error`.
- Failures are triaged: the resolver is fixed only where its schema is wrong or too strict; anything else
  is a catalog bug that is reported, with no allowlist.
- Narrow the rule "tests never use the real default location" to the default suite; token and URL-safety
  rules are unchanged.

## Capabilities

### New Capabilities
- `real-catalog-validation`: opt-in test and workflow that resolve the public catalog with strict validation.

### Modified Capabilities

## Impact

- New `tests/test_real_catalog.py`, `pyproject.toml` pytest config, new workflow file.
- Docs: `AGENTS.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/TESTING.md`, `docs/DEVELOPMENT.md`; a
  comment in `tests/test_catalog_source.py` if it states the old rule.
- Possible schema or overlay fixes (and regenerated `schemas/`) if the real catalog exposes over-strict schemas.
- No change to resolver runtime behavior, CLI or output.
