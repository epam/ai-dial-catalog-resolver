# Proposal

## Why

Core 0.51.0 introduces spending limits: Policy, PolicyAssignment and GlobalSettings (with Package, covered by the previous change). The provider 0.3.10 manages all three as `aidial_policy`, `aidial_policy_assignment` and `aidial_global_settings`. Supporting them lets a consumer keep budgets and settings next to the models they govern.

## What Changes

- New kinds `Policy` (section `policies`, `aidial_policy`, collection `policies`), `PolicyAssignment` (`policyAssignments`, `aidial_policy_assignment`, collection `policy_assignments`) and `GlobalSettings` (`globalSettings`, `aidial_global_settings`, collection `settings`).
- Per-kind path rule on `Kind`: a single name (default), nested up to N levels, or fixed. Policy allows `<name>` or `<costObject>/<name>`; PolicyAssignment requires exactly `<costObject>/<id>`; GlobalSettings has the fixed path `global`, so `metadata.path` is optional and a second document in a bucket is a collision.
- All three are `platform` bucket only (per the provider).
- Apply batch manifest kind for GlobalSettings is `Settings` (`MANIFEST_KINDS`).
- `required` mirrors the provider; cross-field rules in `lint` (Policy `priority` required for a budget and forbidden for a cap; `quantity` only `cost`; PolicyAssignment needs a `subject` on itself or its policy is not checked statically).
- Links: PolicyAssignment `policy` to the Policy's path; Policy `object` entries `@<package>` to the Package `reference`. `Key.budget.policy` stays a plain string.
- Preview status documented in README and `docs/KNOWN_GAPS.md`; no feature flag.

## Capabilities

### New Capabilities

### Modified Capabilities
- `resource-kinds`: the three kinds.
- `resource-placement`: bucket rule and the per-kind path rule.
- `terraform-output`: resource types, links.
- `authoring-schemas`: schemas.
- `core-apply`: batch manifest kind name and nested paths in URLs.

## Impact

`kinds.py` (`Kind` path field, `check_placement`, `_bad_path`), `apply.py` (`Resource.location`, `MANIFEST_KINDS`), generator `metadata_node`, schemas, tests, fixtures, Core integration tests (GlobalSettings test deletes its settings afterwards), README and `docs/`.
