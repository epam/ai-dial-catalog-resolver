# Proposal

## Why

Core 0.51.0 adds the Router deployment type (proxy or decision mode) and the Package resource (a named list of deployments used by spending policies). The provider 0.3.10 supports both as `aidial_router` and `aidial_package`, so the resolver can emit and apply them on both output paths. Aliases may also target a router.

## What Changes

- New kinds `Router` (section `routers`, resource `aidial_router`, Core collection `routers`) and `Package` (section `packages`, resource `aidial_package`, collection `packages`).
- Both are `platform` bucket only; `metadata.path` is a single Core name with no `/`.
- Schemas `router.json` and `package.json`; `required` mirrors the provider (`Package.deployments`). Cross-field rules in `lint`: a Router `decision` needs `mode: decision`; `deployments` is a non-empty list.
- Links: an Alias `target_path` of `routers/<name>` links to the Router's `api_name`; a Package's `reference` (`@<path>`) is a link target for Policy `object` entries (used by the next change).
- Apply: both go through the existing PUT then batch fallback; dependency order follows references (Router after its ApplicationTypeSchema, Alias after Router).
- Preview status documented (both are `x-preview` in Core).

## Capabilities

### New Capabilities

### Modified Capabilities
- `resource-kinds`: Router and Package kinds.
- `resource-placement`: bucket and path rules for the two kinds.
- `terraform-output`: resource types and links.
- `authoring-schemas`: schemas for the two kinds.

## Impact

`kinds.py`, `schemas/`, generator `CORE_KINDS` and overlay, `apply.py` (none expected beyond registry order), tests (registry dicts, fixtures, Core integration), README and `docs/`.
