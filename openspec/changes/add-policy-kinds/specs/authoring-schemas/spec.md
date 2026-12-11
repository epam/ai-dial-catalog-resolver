## ADDED Requirements

### Requirement: Policy kind schemas
The package SHALL ship `policy.json`, `policyassignment.json` and `globalsettings.json`, generated from Core 0.51.0, with `required` from the provider's required attributes. Cross-field rules SHALL live in the kind's `lint` hook, not in the schema.

#### Scenario: Print a schema
- **WHEN** the user runs with `--print-schema policy`
- **THEN** the Policy schema is printed
