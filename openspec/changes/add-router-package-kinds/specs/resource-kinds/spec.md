## ADDED Requirements

### Requirement: Router kind
A document with `kind: Router` SHALL be resolved like the other kinds and written as `router.<name>.<fmt>`. Its section is `routers`. Its spec follows Core's Router body (a Model-like deployment with `interfaces`, `mode`, `decision`, `applicationTypeSchemaId` and `applicationProperties`).

#### Scenario: Router in decision mode
- **WHEN** a Router has `mode: decision` and a `decision` block
- **THEN** it resolves with no lint message

#### Scenario: Decision without mode
- **WHEN** a Router has a `decision` block and no `mode: decision`
- **THEN** a schema violation names the Router, reported under the `validate` setting

### Requirement: Package kind
A document with `kind: Package` SHALL be written as `package.<name>.<fmt>`. Its section is `packages`. Its spec has `deployments` (required, a non-empty list whose order is kept) and an optional `description`.

#### Scenario: Empty deployments
- **WHEN** a Package has `deployments: []`
- **THEN** a schema violation names the Package and `deployments`
