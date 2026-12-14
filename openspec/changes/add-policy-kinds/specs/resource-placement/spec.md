## ADDED Requirements

### Requirement: Policy kinds bucket
For `Policy`, `PolicyAssignment` and `GlobalSettings`, `metadata.bucket` SHALL be optional with the default `platform`, and any other value SHALL be an error.

#### Scenario: Other bucket
- **WHEN** a Policy has `metadata.bucket: public`
- **THEN** the run fails naming the Policy and the only allowed value `platform`

### Requirement: Path rule per kind
Each kind SHALL declare how `metadata.path` is checked: a single Core name (the default), nested with a fixed folder count, or fixed. A `Policy` path SHALL be `<name>` or `<costObject>/<name>`. A `PolicyAssignment` path SHALL be exactly `<costObject>/<id>`. A `GlobalSettings` path SHALL be `global`; it is optional and filled in, and any other value SHALL be an error. Every segment follows the Core name characters, and violations SHALL be fatal whatever `validate` says.

#### Scenario: Assignment without a cost object
- **WHEN** a PolicyAssignment has `metadata.path: only-id`
- **THEN** the run fails naming the PolicyAssignment and the expected `<costObject>/<id>`

#### Scenario: Settings path filled in
- **WHEN** a GlobalSettings has no `metadata.path`
- **THEN** its path is `global`

#### Scenario: Two settings documents
- **WHEN** two GlobalSettings documents resolve to the same bucket
- **THEN** the run fails with a placement collision
