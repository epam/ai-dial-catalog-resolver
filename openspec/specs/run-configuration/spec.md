# run-configuration Specification

## Purpose
Defines the one-environment-per-config model: what a config file may set, the project root, the removed multi-environment settings and flags, and the per-kind `resources` sections.

## Requirements

### Requirement: Removed settings rejected
The resolver SHALL fail before writing output when the config sets a removed setting, naming the setting and its replacement. Top-level `include`, `exclude` and `groups` move to `resources.models`, `env.path` to `resourcesPath`, and `terraform.bucket`/`path`, and `resources.<section>.terraform.bucket`/`path`, move to `metadata.bucket` and `metadata.path` of the documents. `terraform.resourceType`/`name` and every `resources.<section>.terraform` block (even an empty one) are removed: the resource type is fixed per kind and the provider computes `name`. `roles.schema` was never read and has no replacement.

#### Scenario: Top-level include
- **WHEN** the config has a top-level `include`
- **THEN** the run fails saying it moved to `resources.models.include`

#### Scenario: Environment override path
- **WHEN** the config sets `env.path`
- **THEN** the run fails saying it was replaced by `resourcesPath`

#### Scenario: Shared Terraform settings
- **WHEN** the config sets `terraform.resourceType` or `terraform.name`
- **THEN** the run fails saying the setting was removed, and naming `terraform.schema` and `terraform.linkReferences` as the only settings left in `terraform`

#### Scenario: Terraform block of a section
- **WHEN** the config sets `resources.models.terraform`, even as an empty mapping
- **THEN** the run fails saying the block was removed, that the resource type is fixed per kind and that `name` is computed by the provider

#### Scenario: Placement settings
- **WHEN** the config sets `resources.models.terraform.bucket`, `resources.roles.terraform.path` or the top-level `terraform.bucket`
- **THEN** the run fails saying the setting was replaced by `metadata.bucket` / `metadata.path` in the resource documents and group fragments

#### Scenario: Unused role schema
- **WHEN** the config sets `roles.schema`
- **THEN** the run fails saying the setting was removed because it was never read

### Requirement: Command-line interface
The resolver SHALL accept `-c/--config PATH`, `-f/--format FORMAT`, `--validate`, `--print-schema KIND`, `--apply`, `--dry-run` and `--version`. `--config` SHALL be relative to the current directory and SHALL default to `config.yaml`. `--print-schema` and `--version` SHALL need no config file. `--dry-run` SHALL be accepted only with apply enabled.

#### Scenario: Default config file
- **WHEN** the resolver is run with no `--config` in a directory containing `config.yaml`
- **THEN** that file is used as the config

#### Scenario: Default config missing
- **WHEN** the resolver is run with no `--config` and the current directory has no `config.yaml`
- **THEN** the run fails with an error naming the expected path `config.yaml` and the `--config` flag

#### Scenario: Explicit config
- **WHEN** the resolver is run with `--config prod.yaml`
- **THEN** `prod.yaml` is the config and no `config.yaml` is required

#### Scenario: Print a schema without a config
- **WHEN** the resolver is run with `--print-schema role` and no config file exists
- **THEN** the Role schema is written to stdout and the run succeeds

#### Scenario: Validate and print together
- **WHEN** the resolver is run with both `--validate` and `--print-schema model`
- **THEN** the run fails explaining that the flags are exclusive

#### Scenario: Dry run without apply
- **WHEN** the resolver is run with `--dry-run` and apply is not enabled
- **THEN** the run fails explaining that `--dry-run` needs apply

### Requirement: Project root
The project root SHALL be the directory that holds the config file. Every relative path in the config SHALL resolve against it, independent of the current directory.

#### Scenario: Config at the repo root
- **WHEN** the config is `consumer-repo/dev.yaml`
- **THEN** relative paths in it, such as `groupsPath: groups/`, resolve under `consumer-repo/`

#### Scenario: Run from elsewhere
- **WHEN** the resolver is run from `/tmp` with `--config /work/consumer-repo/dev.yaml`
- **THEN** relative paths resolve under `/work/consumer-repo/`

### Requirement: One environment per config
A config SHALL describe exactly one environment, with every setting at the config root. Several environments SHALL be resolved by running the resolver once per config file.

#### Scenario: Two environments in one repo
- **WHEN** a repo holds `dev.yaml` and `prod.yaml` with different `output.path` settings
- **THEN** running the resolver with each config writes each environment's output to its own directory

#### Scenario: Environments section rejected
- **WHEN** a config has an `environments` key
- **THEN** the run fails before writing output, with an error saying environments were removed and each one should become its own config file

### Requirement: Environment flags removed
The resolver SHALL fail with an error naming the replacement when `-e`, `--env` or `--all` is passed.

#### Scenario: Env flag
- **WHEN** the resolver is run with `--env dev`
- **THEN** the run fails with an error saying `--env` was removed and to pass that environment's config with `--config`

#### Scenario: All flag
- **WHEN** the resolver is run with `--all`
- **THEN** the run fails with an error saying `--all` was removed and to run once per config file

### Requirement: Link references setting
The config MAY set `terraform.linkReferences` to `true` or `false`, and it SHALL default to `true`. Any other value SHALL fail the run before writing output, naming the setting.

#### Scenario: Default
- **WHEN** the config has no `terraform.linkReferences`
- **THEN** references between resources are linked in Terraform output

#### Scenario: Turned off
- **WHEN** the config sets `terraform.linkReferences: false`
- **THEN** references stay strings

#### Scenario: Not a boolean
- **WHEN** the config sets `terraform.linkReferences: "yes"`
- **THEN** the run fails naming `terraform.linkReferences`

### Requirement: Apply section
The config MAY set `apply` with `enabled` (default `false`), `url`, `apiKey` (an `@{env.NAME}` reference), `timeout` (seconds, default 30) and `insecure` (default `false`). Unknown `apply` keys SHALL be an error.

#### Scenario: Defaults
- **WHEN** the config has no `apply` section
- **THEN** apply is disabled

#### Scenario: Unknown key
- **WHEN** the config sets `apply.retries`
- **THEN** the run fails naming the unknown key
