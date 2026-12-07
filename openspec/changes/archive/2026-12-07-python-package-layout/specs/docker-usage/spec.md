# Spec Delta

## MODIFIED Requirements

### Requirement: Image invocation
The image SHALL run the installed `ai-dial-catalog-resolver` command as its entrypoint, so every argument after the image name is a resolver CLI argument (`--config`, `--format`, `--version`).

#### Scenario: Flags after the image name
- **WHEN** the user runs the image with `--config dev.yaml --format tf`
- **THEN** the resolver renders that config exactly as `ai-dial-catalog-resolver --config dev.yaml --format tf` would
