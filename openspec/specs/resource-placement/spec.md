# resource-placement Specification

## Purpose
Defines where a resolved resource lives in Core: the `metadata.bucket` and `metadata.path` of every document, which buckets each kind allows, how they are checked and how they are kept unique.

## Requirements

### Requirement: Metadata block
Every resource document MAY carry a top-level `metadata` mapping with `bucket` and `path`, next to `spec`. It SHALL NOT be part of the resource body sent to Core, and SHALL NOT be written to `json` or `yaml` output; it only places the resource (Terraform `bucket` and `path`, and the API URL). After the layers are merged, a document with no `metadata.path` SHALL be an error naming the kind and the document.

#### Scenario: Path from the document
- **WHEN** a Model has `metadata: {path: "models.alpha"}` and no group sets one
- **THEN** its path is `models.alpha`

#### Scenario: Path from a group
- **WHEN** a group fragment has `metadata: {path: "models.@{name}"}` and applies to the model `alpha.chat`
- **THEN** the model's path is `models.alpha.chat`

#### Scenario: No implicit path
- **WHEN** no layer sets `metadata.path` for a Model `alpha.chat`
- **THEN** the run fails naming the Model `alpha.chat` and `metadata.path`

### Requirement: Bucket rules per kind
For `Model`, `Role`, `CatalogSchema`, `Key`, `Route`, `ApplicationTypeSchema`, `Interceptor` and `Translator`, `metadata.bucket` SHALL be optional with the default `platform`, and any other value SHALL be an error. For `Alias`, `metadata.bucket` SHALL be optional with the default `platform`, and the only other allowed value SHALL be `public`. For `Application` and `ToolSet`, `metadata.bucket` SHALL be required and any non-empty string is accepted.

#### Scenario: Default bucket
- **WHEN** a Role has `metadata: {path: user}` and no `bucket`
- **THEN** its bucket is `platform`

#### Scenario: Other bucket on a platform kind
- **WHEN** a Model has `metadata.bucket: platform-dev`
- **THEN** the run fails naming the Model, `metadata.bucket` and the only allowed value `platform`

#### Scenario: Interceptor outside platform
- **WHEN** an Interceptor has `metadata.bucket: public`
- **THEN** the run fails naming the Interceptor, `metadata.bucket` and the only allowed value `platform`

#### Scenario: Public alias
- **WHEN** an Alias has `metadata: {bucket: public, path: fast}`
- **THEN** its bucket is `public`

#### Scenario: Alias in another bucket
- **WHEN** an Alias has `metadata.bucket: apps`
- **THEN** the run fails naming the Alias and the allowed values `platform` and `public`

#### Scenario: Required bucket
- **WHEN** an Application has `metadata: {path: chat}` and no `bucket`
- **THEN** the run fails naming the Application and `metadata.bucket`

### Requirement: Default applied once
The default bucket SHALL be applied once, right after the layers are merged and before validation and `@{...}` expansion, so that every later step sees an explicit `metadata.bucket`.

#### Scenario: Explicit in Terraform
- **WHEN** a Model with only `metadata.path` is written as `tf`
- **THEN** the resource has `bucket = "platform"`

### Requirement: Values checked after expansion
`metadata.bucket` and `metadata.path` SHALL be `@{...}` templates expanded like any other document string (`@{name}`, `@{spec.<field>}`, `@{env.NAME}`). After expansion, `path` SHALL be a non-empty string made only of the characters Core accepts in one name segment (letters, digits and `. _ % : @ [ ] ( ) -`), so it has no `/`, no whitespace, no control character and no `.` or `..` segment. A violation SHALL be an error naming the kind, the document and the reason.

#### Scenario: Nested path
- **WHEN** a path expands to `models/openai/gpt-5`
- **THEN** the run fails naming the document and the reason, because Core answers 400 to a `/` in a path

#### Scenario: Invalid paths
- **WHEN** a path expands to `/x`, `x/`, `a//b`, `a/../b`, `a b` or `   `
- **THEN** the run fails naming the document and the reason

#### Scenario: Core name characters
- **WHEN** a path expands to `gpt-5.6_luna:v2`
- **THEN** it is accepted

### Requirement: Placement errors ignore the validate setting
A missing or invalid `metadata.path`, a missing or disallowed `metadata.bucket` and a collision SHALL fail the run for every `validate` value, including `off`, and before any file is written or request sent.

#### Scenario: Validate off
- **WHEN** `validate` is `off` and a Model has no `metadata.path`
- **THEN** the run still fails and writes nothing

### Requirement: Unique placement
Two resolved documents of one kind SHALL NOT have the same `(bucket, path)`. A collision SHALL be an error naming both documents and the shared `<bucket>/<path>`.

#### Scenario: Shared path
- **WHEN** a group sets `metadata.path: models` for every Model and two Models are resolved
- **THEN** the run fails naming both Models and `platform/models`

#### Scenario: Same path, different kinds
- **WHEN** a Model and a Role both have path `x`
- **THEN** there is no collision

### Requirement: Selection on metadata
`include`/`exclude` selectors and group `select` clauses MAY match `.metadata.<field>` through the existing selector syntax. They SHALL see the values as merged so far, before `@{...}` expansion, and `include`/`exclude` SHALL be evaluated on catalog documents before groups apply.

#### Scenario: Group matches on path
- **WHEN** an earlier group sets `metadata.path: shared.x` and a later rule selects `.metadata.path == "shared.*"`
- **THEN** the later group also applies

#### Scenario: Include sees the catalog value only
- **WHEN** `include.select` is `.metadata.bucket == "platform"` and only a group would set that bucket
- **THEN** the catalog document is not selected by that clause
