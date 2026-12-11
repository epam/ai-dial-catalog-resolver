## ADDED Requirements

### Requirement: Router and Package placement
For `Router` and `Package`, `metadata.bucket` SHALL be optional with the default `platform`, and any other value SHALL be an error. `metadata.path` SHALL be a single Core name with no `/`.

#### Scenario: Default bucket
- **WHEN** a Package has `metadata: {path: team}` and no bucket
- **THEN** its bucket is `platform`

#### Scenario: Nested router path
- **WHEN** a Router has `metadata.path: a/b`
- **THEN** the run fails naming the Router and `metadata.path`
