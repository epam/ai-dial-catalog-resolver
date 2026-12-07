# document-validation Specification

## Purpose
Defines how the resolver checks merged resources and group files against the authoring schemas: the `validate` setting (warn, error, off) and the validate-only run.

## Requirements

### Requirement: Merged resources validated
After a resource's layers (catalog, groups, overrides) are merged and before its references are expanded, the resolver SHALL validate it against the schema of its kind when that kind has one. A resolved resource that is not selected for output SHALL NOT be validated. An `apiVersion` is checked as before and SHALL NOT depend on this step.

#### Scenario: Override breaks the shape
- **WHEN** a consumer override sets a Model's `spec.type` to a value Core does not allow
- **THEN** validation reports that Model, naming the property and the offending value

#### Scenario: Placeholder accepted
- **WHEN** a catalog Model has `endpoint: ""` and an override later sets it
- **THEN** no violation is reported for `endpoint`

#### Scenario: New kind validated
- **WHEN** a merged Interceptor has no `endpoint`
- **THEN** validation reports that Interceptor and names `endpoint`

#### Scenario: Kind without a schema
- **WHEN** a CatalogSchema or ApplicationTypeSchema document is resolved
- **THEN** it is not validated against a schema

### Requirement: Group files validated
Each group file used by a run SHALL be validated against the Group schema when it is read.

#### Scenario: Group envelope broken
- **WHEN** a group file has `labels: {tier: 3}`
- **THEN** validation reports the file and the label

### Requirement: Validate setting
The config SHALL accept `validate` with the value `warn`, `error` or `off`, defaulting to `warn`. With `warn`, each violation SHALL be written to stderr and the run SHALL continue; with `error`, any violation SHALL fail the run after all violations are reported; with `off`, no validation SHALL run. Any other value SHALL be an error naming the setting.

#### Scenario: Warn by default
- **WHEN** a Model violates its schema and the config has no `validate`
- **THEN** the violation is written to stderr and the output is still written

#### Scenario: Error mode
- **WHEN** `validate: error` and two Models violate their schemas
- **THEN** the run fails reporting both, and writes no output

#### Scenario: Off
- **WHEN** `validate: off` and a Model violates its schema
- **THEN** nothing about validation is written

#### Scenario: Invalid value
- **WHEN** the config has `validate: strict`
- **THEN** the run fails naming `validate` and the accepted values

### Requirement: Validate-only run
`--validate` SHALL run the pipeline up to and including validation, report violations, and exit without writing or pruning any output file. It SHALL treat violations as errors regardless of the `validate` setting, except that `validate: off` SHALL be an error with `--validate`. The exit status SHALL be 0 when nothing is reported and non-zero otherwise.

#### Scenario: Clean catalog
- **WHEN** `--validate` is run on a config whose resources all validate
- **THEN** the run exits 0 and the output directory is unchanged

#### Scenario: Violation
- **WHEN** `--validate` is run and one Model violates its schema
- **THEN** the run exits non-zero, naming the Model, and the output directory is unchanged

#### Scenario: Validation turned off
- **WHEN** `--validate` is run with `validate: off` in the config
- **THEN** the run fails explaining that the two cannot be combined

### Requirement: Application deployment target
An Application SHALL either run somewhere or be schema-based, as DIAL Core 0.50.1 enforces: with `application_type_schema_id` (or `applicationTypeSchemaId`) set, `endpoint`, `mcp` and `function` SHALL all be unset; without it, at least one of `endpoint`, `mcp`, `function` and `interfaces` SHALL be set. A document that breaks this SHALL be reported as a violation through the same channel and the same `validate` setting as schema violations: written to stderr with `warn`, failing the run with `error`, and not checked with `off`. A property whose value is a reference (`@{...}`) SHALL count as set.

#### Scenario: Schema and endpoint
- **WHEN** an Application has `endpoint` and `applicationTypeSchemaId`
- **THEN** a violation names the Application and both properties

#### Scenario: Nowhere to run
- **WHEN** an Application has none of `endpoint`, `mcp`, `function`, `interfaces` and `application_type_schema_id`
- **THEN** a violation names the Application

#### Scenario: Valid forms
- **WHEN** an Application has only `endpoint`, or only `mcp`, or only `application_type_schema_id`
- **THEN** no violation is reported

#### Scenario: Error mode
- **WHEN** `validate: error` and an Application has both `endpoint` and `application_type_schema_id`
- **THEN** the run fails and writes no output
