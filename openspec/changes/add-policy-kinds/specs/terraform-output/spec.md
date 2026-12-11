## ADDED Requirements

### Requirement: Policy resources
A Policy SHALL be written as `aidial_policy`, a PolicyAssignment as `aidial_policy_assignment` and GlobalSettings as `aidial_global_settings` (with only `bucket`, as its path is fixed). `id`, `costObject` and `name` SHALL NOT be written, since Core derives them from the path.

#### Scenario: Settings block
- **WHEN** a GlobalSettings is rendered as `tf`
- **THEN** the block has `bucket` and no `path`

### Requirement: Policy links
A PolicyAssignment `policy` SHALL link to the Policy's `path`, and a Policy `object` entry of the form `@<package>` SHALL link to the Package's `reference`, when linking is on and the target is in the run. `Key.budget.policy` SHALL stay a literal string.

#### Scenario: Linked policy
- **WHEN** an assignment names a Policy resolved in the same run
- **THEN** its `policy` is a reference to that resource's `path`
