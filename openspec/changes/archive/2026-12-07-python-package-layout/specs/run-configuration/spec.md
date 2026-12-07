# Spec Delta

## ADDED Requirements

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
