# Design

## Context

`tests/fixtures/catalog` is synthetic; tests are forbidden from using the real default location
(`AGENTS.md`, `docs/ARCHITECTURE.md`). The real catalog's `ci/resolve.yaml` sets `validate: error`,
`catalog.location: ..` and `catalog.path: catalog/`, selects every application, toolset and
application type schema, and writes to `@{env.OUT_DIR}`. `..` makes it usable only from a checkout.

## Goals / Non-Goals

**Goals:** catch schema and pipeline breakage on real data; keep `make test` offline.

**Non-Goals:** applying to Core, Terraform provider schema checks, pinning the catalog, copying catalog data into the repo.

## Decisions

- **Fetch with `catalog_source`** into a temp directory (the whole repository, as `ci/` is outside `catalog/`),
  then run `<checkout>/ci/resolve.yaml`. Alternative, `git clone`: rejected, the resolver needs no `git` executable.
  This also exercises the HTTPS git path on the real repository. If `open_catalog` cannot return the repo root,
  use `catalog_source` with `path: ""` through a small helper inside the test, not new resolver behavior.
- **In-process `main()`** with `--config` and `--format`, `OUT_DIR` set per format with `monkeypatch`, stderr via `capsys`.
- **Marker, not env var**: `markers` plus `addopts = -m "not real_catalog"`; the workflow passes `-m real_catalog`
  (a later `-m` overrides `addopts`). A skipped test could hide a misconfigured job; a deselected one cannot be mistaken for a pass.
- **Ref**: `REAL_CATALOG_REF` env var read by the test, default `development`; the workflow sets it from the `ref` input.
- **Formats**: `json`, `yaml`, `tf.json`, parametrized. `tf` is added only if it costs no extra fetch (one module-scoped fetch is shared).
- **Kind completeness** is read from the output file names (`<kind>.<name>.<fmt>`).
- **Workflow**: Python 3.14, Poetry install, `pytest -m real_catalog`; `permissions: contents: read`; not required in branch protection (a repository setting, noted in docs).

## Risks / Trade-offs

- [PRs show red for upstream catalog changes] → accepted, non-blocking; `ref` input for bisecting.
- [Network flakiness] → one module-scoped fetch; a failed fetch fails loudly with the scrubbed error.
- [Real data exposes schema strictness] → triage per the no-allowlist requirement; regenerate schemas via the overlay, never by hand.
- [Catalog's `ci/resolve.yaml` changes shape] → the test follows it; a break is a signal.
