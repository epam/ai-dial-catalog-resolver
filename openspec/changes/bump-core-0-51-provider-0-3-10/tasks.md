## 1. Pins and fixtures

- [x] 1.1 Run `tests/refresh_provider_schema.sh 0.3.10`; set `terraform.PROVIDER_VERSION = "0.3.10"`
- [x] 1.2 Run `tools/gen_schemas.py --core-version 0.51.0`; set the image tag in `dial-core/docker-compose.yml` to 0.51.0 (ask the user to restart the local Core)
- [x] 1.3 Review the regenerated schema diff and the overlay (overlay `PricingRate` made object-only: Core now takes a string or a rate at each price field); fix fixtures and tests that now warn (`Translator.out`)

## 2. Behaviour

- [x] 2.1 Add `MODERATION` and `TRANSCRIPTION` to `TYPE_ENUM`
- [x] 2.2 Fixture cases: `analyticsSecured` on each kind, Application `resourceDependencies`, Key `budget`, new model types
- [x] 2.3 Alias `target.path: routers/<name>` accepted in schema and written as `target_path`

## 3. Docs and verification

- [x] 3.1 README, `docs/SCHEMAS.md`, `docs/TERRAFORM_OUTPUT.md`, `docs/KNOWN_GAPS.md`, `docs/ARCHITECTURE.md`, AGENTS.md
- [x] 3.2 `make lint` and `make test` pass
