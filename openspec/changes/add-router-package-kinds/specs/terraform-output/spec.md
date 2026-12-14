## ADDED Requirements

### Requirement: Router and Package resources
A Router SHALL be written as `aidial_router` and a Package as `aidial_package`. A Router's `interfaces` keys stay camelCase and each interface's fields convert normally, as for a Model. A Package's computed `reference` (`@<path>`) is available as a link target.

#### Scenario: Router resource
- **WHEN** a Router is rendered as `tf`
- **THEN** the block is `resource "aidial_router" "<name>"` with `bucket` and `path` from `metadata`

### Requirement: Router link from an Alias
A reference to a Router in an Alias `target_path` SHALL link to its `api_name` when linking is on.

#### Scenario: Unmatched router
- **WHEN** an Alias targets `routers/other` and no such Router is in the run
- **THEN** the value stays a literal string
