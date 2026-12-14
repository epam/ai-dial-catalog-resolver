## ADDED Requirements

### Requirement: Policy kinds in apply
`apply` SHALL push Policy, PolicyAssignment and GlobalSettings to `policies`, `policy_assignments` and `settings` by PUT, with nested paths kept in the URL and each segment percent-encoded. In the admin apply batch fallback GlobalSettings SHALL be sent as kind `Settings`. Dependency order SHALL put a Package before a Policy that names it and a Policy before an assignment that references it.

#### Scenario: Batch name
- **WHEN** the fallback batch includes GlobalSettings
- **THEN** its manifest entry has `kind: Settings`

#### Scenario: Order
- **WHEN** an assignment references a Policy in the same run
- **THEN** the Policy is pushed first
