## 1. Kinds

- [x] 1.1 `kinds.py`: `Kind` entries and `*_RESOURCE` constants for Router and Package; Alias `routers` prefix; link values
- [x] 1.2 Generator `CORE_KINDS`, overlay `required`, regenerate `router.json` and `package.json`; `schemas.py` names
- [x] 1.3 `lint` hooks (Router decision/mode, endpoint; Package deployments)

## 2. Tests

- [x] 2.1 Registry dicts in `test_kinds.py`, `test_apply.py`, `test_apply_contract.py`, `test_schemas.py`, `test_core_integration.py`
- [x] 2.2 Fixtures: Router, Package, Alias to router, in catalog and consumer; Terraform and apply order cases
- [x] 2.3 `tests/consumers/local-core` documents for both; Core integration test (needs the local Core on 0.51.0)

## 3. Docs and verification

- [x] 3.1 README, RESOURCE_DOCUMENTS, SCHEMAS, TERRAFORM_OUTPUT, APPLY, REFERENCES, KNOWN_GAPS (preview), ARCHITECTURE, AGENTS.md
- [x] 3.2 `make lint`, `make test`
