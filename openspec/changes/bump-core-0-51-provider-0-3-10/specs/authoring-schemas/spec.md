## ADDED Requirements

### Requirement: Core 0.51.0 fields on existing kinds
The schemas generated from Core 0.51.0 SHALL accept `analyticsSecured` (boolean) on Model, Interceptor, ToolSet, Application and Alias, `resourceDependencies` on Application and `budget` (`costObject`, `policy`) on Key, and SHALL list `MODERATION` and `TRANSCRIPTION` among the Model types.

#### Scenario: Analytics flag accepted
- **WHEN** a Model spec sets `analyticsSecured: true` and `validate` is `error`
- **THEN** the run reports no schema violation for that field

#### Scenario: Key budget accepted
- **WHEN** a Key spec has `budget: {costObject: ORG, policy: team-budget}`
- **THEN** the run reports no schema violation

### Requirement: Translator out is required
The Translator schema SHALL require `out` as well as `baseUrl` and `in`, following Core 0.51.0. A document without it SHALL be reported under the `validate` setting, never as a placement error.

#### Scenario: Missing out under warn
- **WHEN** a Translator spec has no `out` and `validate` is `warn`
- **THEN** a warning names the Translator and `out`, and the file is still written
