## ADDED Requirements

### Requirement: Moderation and transcription model types
A Model `type` of `moderation` or `transcription` (any letter case) SHALL be written to Terraform as the upper-case enum value, like `chat`, `completion` and `embedding`. Any other type SHALL remain an error.

#### Scenario: Transcription model
- **WHEN** a Model has `type: transcription` and the output format is `tf`
- **THEN** the resource sets `type = "TRANSCRIPTION"`

#### Scenario: Unknown type
- **WHEN** a Model has `type: VIDEO`
- **THEN** the run fails naming the Model and the allowed types

### Requirement: Alias router target
An Alias `target.path` beginning `routers/` SHALL be written as `target_path` and, when linking is on and the router is in the run, linked to the router's `api_name` as a template string.

#### Scenario: Linked router
- **WHEN** an Alias targets `routers/fast` and a Router `fast` is resolved in the same run
- **THEN** `target_path` is `"routers/${aidial_router.<name>.api_name}"`
