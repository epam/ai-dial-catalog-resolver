# Proposal

## Why

DIAL Core 0.51.0 and the `epam/aidial` Terraform provider 0.3.10 are out. The resolver still pins Core 0.50.9 and provider 0.3.7, so its schemas reject or ignore new fields (`analyticsSecured`, Application `resource_dependencies`, Key `budget`), its Terraform output refuses the new model types, and Aliases cannot target a router. This change moves the pins and picks up the additive fields on existing kinds. The new resource kinds follow in two separate changes of the same MR.

## What Changes

- Pin Core 0.51.0 (not 0.51.1): `schemas/meta.json`, the `dial-core/docker-compose.yml` image tag, regenerated `schemas/*.json`.
- Pin provider 0.3.10: re-sync `tests/fixtures/provider-schema.json` and `.meta.json`, bump `terraform.PROVIDER_VERSION`.
- New fields on existing kinds flow through the regenerated schemas and the provider schema: `analyticsSecured` (Model, Interceptor, ToolSet, Application, Alias), Application `resourceDependencies`, Key `budget`.
- Model `type` accepts `MODERATION` and `TRANSCRIPTION` in Terraform output.
- An Alias `target.path` may name `routers/<name>`; `presentAs` may be `router`.
- Core now requires `Translator.out`; validation reports it under the default `validate: warn`. Documents that omit it keep resolving.
- Compatibility: documents that use none of the new fields resolve and apply to Core 0.50.x unchanged. The schema set is generated from 0.51.0 only; no per-Core schema switch.

## Capabilities

### New Capabilities

### Modified Capabilities
- `authoring-schemas`: pinned Core version, new fields on existing kinds, `Translator.out` required.
- `terraform-output`: model types `MODERATION` and `TRANSCRIPTION`, alias router target.

## Impact

`schemas/`, `tools/gen_schemas.py` and overlay, `terraform.py` (`PROVIDER_VERSION`, `TYPE_ENUM`, alias target link prefixes in `kinds.py`), test fixtures, `dial-core/docker-compose.yml` (the local Core must be restarted), README and `docs/` (SCHEMAS, TERRAFORM_OUTPUT, KNOWN_GAPS, ARCHITECTURE). Commit title is `feat:`; `pyproject.toml` stays at 0.1.0.
