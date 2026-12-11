## 1. Path rule

- [x] 1.1 Add the path-rule field to `Kind`; use it in `check_placement`/`_bad_path`, `apply_default_bucket`-style fill for the fixed path, `Resource.location`
- [x] 1.2 Generator `metadata_node` (path optional for fixed, pattern for nested); tests in `test_placement.py` and `test_kinds.py`

## 2. Kinds

- [x] 2.1 `kinds.py`: three `Kind` entries, constants, references and link values; `MANIFEST_KINDS["GlobalSettings"]`
- [x] 2.2 Generator `CORE_KINDS`, overlay `required`, regenerate schemas; `schemas.py` names
- [x] 2.3 `lint` hooks (Policy, PolicyAssignment, GlobalSettings)
- [x] 2.4 Terraform: no `path` for GlobalSettings, do not write `id`/`costObject`/`name`

## 3. Tests

- [x] 3.1 Registry dicts and fixtures for the three kinds; link and apply-order cases
- [x] 3.2 `local-core` documents and Core integration tests (settings deleted afterwards; needs Core 0.51.0 restarted on the host)

## 4. Docs and verification

- [x] 4.1 README, RESOURCE_DOCUMENTS, SCHEMAS, TERRAFORM_OUTPUT, APPLY, REFERENCES, KNOWN_GAPS (preview), ARCHITECTURE, AGENTS.md
- [x] 4.2 `make lint`, `make test`, Core integration run
