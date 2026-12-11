## Context

The three kinds live under `/v1/policies`, `/v1/policy_assignments` and `/v1/settings`, are in Core's batch union and are `x-preview`. Placement today accepts one Core name and requires `metadata.path`, so nested paths and a path-less singleton fail.

## Decisions

- **One `Kind` field for the path rule** (single / nested with N folders / fixed value). `check_placement`, `Resource.location` and the generator's `metadata_node` read it, keeping one source of truth like `Kind.buckets`.
- **GlobalSettings** keeps its Core path `global` internally for the URL; Terraform omits `path` (the provider has none). One document per bucket via the existing collision check.
- **Batch name** via `MANIFEST_KINDS = {..., "GlobalSettings": "Settings"}`.
- **Required** from the provider; cross-field rules in `lint` (priority vs kind, quantity `cost` only, per values, `subject` not empty).
- **Links**: Policy gets `link_attribute="path"` for assignments; Package `reference` for Policy `object`. `Key.budget.policy` stays literal since Core does not say path or id.
- **Preview**: documented, no flag; `validate: warn` softens drift.

## Risks

- A PolicyAssignment needs a `subject` on itself or its policy (Core 422); not statically checkable across a run when the policy is outside it. Left to Core.
- Core integration tests must not leave settings behind; the GlobalSettings test deletes them.
- The local Core must be on 0.51.0 for those tests.

## Findings during apply

- Core's OpenAPI types `PolicyObjectSet` as `type: object` with a `oneOf` of string and array, which nothing matches; the overlay replaces it.
- Core reads a PolicyAssignment's cost object from the body, not the path (422 "costObject is pinned by neither the policy nor the assignment"). A `Kind.derive` hook fills `costObject` from the path folder for json, yaml and apply; Terraform leaves it to the provider (`cost_object` is computed). A Policy's `id` and cost object are derived by Core and are not written.
- YAML reads a bare `TRUE` as a boolean, so a subject `function` must be quoted.
