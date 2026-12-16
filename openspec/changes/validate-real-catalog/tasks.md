# Tasks

## 1. Test infrastructure

- [x] 1.1 Register the `real_catalog` marker and `addopts = -m "not real_catalog"` in `pyproject.toml`. Verify: `make test` deselects it (`pytest --collect-only -q` shows it deselected) and `pytest -m real_catalog --collect-only` selects it.
- [x] 1.2 Add `tests/test_real_catalog.py`: module-scoped fetch of the catalog (ref from `REAL_CATALOG_REF`, default `development`) into a temp directory with `catalog_source`; parametrize `json`, `yaml`, `tf.json`; run `<checkout>/ci/resolve.yaml` through `main()` with `OUT_DIR` set; assert exit 0, empty stderr, at least one file per kind (Model, Application, ToolSet, ApplicationTypeSchema) and equal file counts across formats. Verify: `.venv/bin/python -m pytest -m real_catalog tests/test_real_catalog.py`.

## 2. Triage

- [x] 2.1 Run the test and triage every failure: fix the overlay or generator (then `tools/gen_schemas.py --core-version X.Y.Z`) only when the schema is wrong or too strict; list catalog defects for the user, no allowlist. Verify: failures are either fixed (test passes) or listed as catalog bugs with the resource and message.

## 3. Workflow

- [x] 3.1 Add `.github/workflows/catalog-validation.yml` (`pull_request` to `development` and `release-*`, daily `schedule`, `workflow_dispatch` with `ref`; `contents: read`; no `continue-on-error`) running `poetry run pytest -m real_catalog`. Verify: the YAML parses, and pinned action SHAs match the ones in `core-integration.yml`.

## 4. Docs

- [x] 4.1 Narrow the "never the real default location" rule in `AGENTS.md`, `docs/ARCHITECTURE.md` and wherever else it is stated (`grep -rn "real default"`), and document the marker, the env var, the workflow and the non-required status in `README.md`, `docs/TESTING.md` and `docs/DEVELOPMENT.md`. Verify: `make lint` passes and `grep` finds no remaining unqualified statement of the old rule.
- [x] 4.2 Run `make lint` and `make test`. Verify: both pass and the default run stays offline.
