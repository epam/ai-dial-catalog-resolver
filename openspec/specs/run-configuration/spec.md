# run-configuration Specification

## Purpose
Defines the one-environment-per-config model: what a config file may set, the project root, and the per-kind `resources` sections.

## Requirements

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

### Requirement: Resolver version pin
When the config sets `resolver.ref`, the resolver SHALL compare it (ignoring one leading `v`) with its reported version before writing anything, and SHALL fail naming both when they differ. A resolver whose version is unknown (`0+unknown`) SHALL NOT satisfy any pin. With no `resolver.ref` the check is skipped.

#### Scenario: Matching pin
- **WHEN** `resolver.ref` is `0.1.0` and the installed version is `0.1.0`
- **THEN** the run proceeds

#### Scenario: Mismatched pin
- **WHEN** `resolver.ref` is `0.2.0` and the installed version is `0.1.0`
- **THEN** the run fails before writing output, naming both versions

#### Scenario: Unknown version
- **WHEN** `resolver.ref` is set and the package is not installed (version `0+unknown`)
- **THEN** the run fails with the pin mismatch error

#### Scenario: Unpinned
- **WHEN** the config has no `resolver.ref`
- **THEN** no version check runs
