# resource-layering Specification

## Purpose
Defines how a resolved document is built from layers: a base document, group fragments, and consumer overrides, with merge semantics kept from the original jq pipeline.

## Requirements

### Requirement: Merge semantics
Every layer SHALL be merged onto the document so far by these rules: mappings merge recursively, a list replaces the earlier list, a scalar replaces the earlier value, and a `null` deletes the key. Merging SHALL NOT modify a shared fragment.

#### Scenario: Nested mapping
- **WHEN** the base has `spec.limits.maxTokens: 10` and a layer has `spec.limits.minTokens: 1`
- **THEN** the result has both keys

#### Scenario: List replaced
- **WHEN** the base has `spec.upstreams: [a, b]` and a layer has `spec.upstreams: [c]`
- **THEN** the result has `spec.upstreams: [c]`

#### Scenario: Null deletes
- **WHEN** a layer sets `spec.pricing: null`
- **THEN** the result has no `spec.pricing`

### Requirement: Layered resource directories
`resourcesPath` SHALL be a directory or a list of directories, defaulting to `resources/`, applied in list order. When several directories define the same `(kind, name)`, each later one SHALL be merged over the earlier ones.

#### Scenario: Shared and environment layers
- **WHEN** `resourcesPath` is `[resources/common/, resources/dev/]` and both define the Role `user`
- **THEN** the `dev` document is merged over the `common` one

#### Scenario: Single string
- **WHEN** `resourcesPath` is `resources/`
- **THEN** it is treated as a one-element list

### Requirement: Overrides and standalone documents
A consumer document whose `(kind, name)` matches a selected catalog document SHALL be that document's override. A consumer document with no catalog match SHALL be standalone, and its first layer SHALL be its base. A match against a catalog document that was not selected SHALL be an error.

#### Scenario: Override
- **WHEN** the catalog Model `alpha.chat` is selected and the resources define a Model `alpha.chat`
- **THEN** the consumer document is merged over the catalog one

#### Scenario: Override of an unselected document
- **WHEN** the catalog Model `beta.chat` is excluded and the resources define a Model `beta.chat`
- **THEN** the run fails naming the consumer file, `beta.chat`, and that it is not selected

#### Scenario: Private model
- **WHEN** the resources define a Model `team.private` that is not in the catalog
- **THEN** it is resolved as a standalone Model

### Requirement: Group fragments
`resources.<section>.groups` SHALL be an ordered list of rules, each with a `name` and optional `names`/`select`. A rule SHALL apply `groupsPath/<name>.yaml` to each document of that kind whose current merged state matches, in list order. A rule with neither `names` nor `select` SHALL match every document of that kind.

#### Scenario: Earlier group enables a later one
- **WHEN** the first group adds `labels.tier: gold` and the second rule selects `.labels.tier == "gold"`
- **THEN** the second group also applies to the documents the first one changed

#### Scenario: Group on another kind
- **WHEN** `resources.roles.groups` lists a group
- **THEN** it is applied only to Role documents

### Requirement: Layer order
A document SHALL be built as: base (the catalog document, or a standalone document's first layer), then the groups of its kind, then each later consumer layer, then reference expansion.

#### Scenario: Override beats group
- **WHEN** a group sets `spec.endpoint: a` and an override sets `spec.endpoint: b`
- **THEN** the resolved `spec.endpoint` is `b`

#### Scenario: Groups on standalone documents
- **WHEN** a standalone Model matches a rule in `resources.models.groups`
- **THEN** that group is merged over the standalone document's first layer

### Requirement: Group fragment files
A group file SHALL have `kind: Group`, `apiVersion: catalog.dialx.ai/v1alpha1`, a `name` equal to the rule's name, and no top-level fields other than `apiVersion`, `kind`, `name`, `labels`, `metadata` and `spec`. Its `labels`, `metadata` and `spec` SHALL be merged, with the merge semantics of `spec`.

#### Scenario: Missing group file
- **WHEN** a rule names a group with no file in `groupsPath`
- **THEN** the run fails naming the expected path

#### Scenario: Name mismatch
- **WHEN** `groups/acme.yaml` has `name: other`
- **THEN** the run fails naming the file and both names

#### Scenario: Earlier apiVersion
- **WHEN** a group file has `apiVersion: models.dialx.ai/v1alpha1`
- **THEN** the run fails naming the file and `catalog.dialx.ai/v1alpha1`

#### Scenario: Group sets metadata
- **WHEN** a group file has `metadata: {path: "models/@{name}"}` and its rule matches a Model
- **THEN** the merged Model has that `metadata.path`

#### Scenario: Null deletes a metadata key
- **WHEN** an override sets `metadata.path: null` after a group set it
- **THEN** the merged document has no `metadata.path`
