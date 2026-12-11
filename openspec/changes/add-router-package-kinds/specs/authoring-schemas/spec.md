## ADDED Requirements

### Requirement: Router and Package schemas
The package SHALL ship `router.json` and `package.json`, generated from Core 0.51.0 with the provider's required attributes in the overlay. `--print-schema` SHALL print them.

#### Scenario: Print a schema
- **WHEN** the user runs with `--print-schema package`
- **THEN** the Package schema is printed
