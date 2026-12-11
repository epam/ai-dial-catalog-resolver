## ADDED Requirements

### Requirement: Policy kind
A document with `kind: Policy` SHALL be written as `policy.<name>.<fmt>`. Its section is `policies`. `kind`, `quantity`, `per`, `object` and `cost` are required. `priority` SHALL be required when the policy `kind` is `budget` and SHALL NOT be set when it is `cap`; a violation is a schema violation reported under `validate`.

#### Scenario: Cap with priority
- **WHEN** a Policy has `kind: cap` and `priority: 1`
- **THEN** a schema violation names the Policy and `priority`

### Requirement: PolicyAssignment kind
A document with `kind: PolicyAssignment` SHALL be written as `policyassignment.<name>.<fmt>`. Its section is `policyAssignments`. `policy` is required.

#### Scenario: Missing policy
- **WHEN** a PolicyAssignment has no `policy`
- **THEN** a schema violation names it and `policy`

### Requirement: GlobalSettings kind
A document with `kind: GlobalSettings` SHALL be written as `globalsettings.<name>.<fmt>`. Its section is `globalSettings`. No field is required.

#### Scenario: Minimal settings
- **WHEN** a GlobalSettings spec is empty
- **THEN** it resolves and is written as an empty body
