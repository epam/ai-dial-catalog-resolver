# docker-usage Specification

## Purpose

Describes how a local user runs the resolver from its Docker image: what is mounted from the host, where generated files land, and how secrets and tokens reach the container.

## Requirements

### Requirement: Image invocation
The image SHALL run the installed `ai-dial-catalog-resolver` command as its entrypoint, so every argument after the image name is a resolver CLI argument (`--config`, `--format`, `--version`).

#### Scenario: Flags after the image name
- **WHEN** the user runs the image with `--config dev.yaml --format tf`
- **THEN** the resolver renders that config exactly as `ai-dial-catalog-resolver --config dev.yaml --format tf` would

### Requirement: Consumer directory mount
The resolver SHALL resolve every config-relative path (`resourcesPath`, `groupsPath`, a local `catalog.location`, `terraform.schema`) against the project root, the directory that holds the config file, so mounting the consumer repo read-only SHALL be sufficient to read the whole consumer configuration.

#### Scenario: Read-only consumer directory
- **WHEN** the consumer repo, with its config files, `env/` and `groups/`, is mounted read-only and `output.path` points to a different mount
- **THEN** the run succeeds and nothing is written under the consumer repo

#### Scenario: Config path relative to the working directory
- **WHEN** the user passes `-w /data/consumer-repo` and `--config dev.yaml` with the consumer repo mounted at `/data/consumer-repo`
- **THEN** the resolver finds the config at `/data/consumer-repo/dev.yaml` and uses `/data/consumer-repo` as the project root

### Requirement: Output directory mount
The resolver SHALL write resolved files to the path named by the config's `output.path`, which MAY be an absolute in-container path or an `@{env.NAME}` reference, so a host directory mounted at that path receives the generated files.

#### Scenario: Absolute output path on a mounted directory
- **WHEN** `output.path` is `/output/dev/` and a host directory is mounted at `/output`
- **THEN** the resolved files appear in that host directory under `dev/`

#### Scenario: Output path from an environment variable
- **WHEN** `output.path` is `@{env.OUTPUT_DIR}` and the container is started with `OUTPUT_DIR=/output`
- **THEN** the resolved files are written to `/output`

#### Scenario: Output path not on a mount
- **WHEN** `output.path` resolves to a location that is not a mounted host directory
- **THEN** the files are written inside the container and are lost when it exits

### Requirement: Secrets passed as environment variables
The resolver SHALL read every `@{env.NAME}` reference and the catalog token from the container's environment, and a user SHALL be able to supply them with `-e NAME` (forwarding the host value without writing it in the command) or `--env-file`. An unset referenced variable SHALL be a fatal error naming the variable.

#### Scenario: Forwarded host variable
- **WHEN** a group fragment sets `key: "@{env.OPENAI_API_KEY}"` and the container is started with `-e OPENAI_API_KEY` while the host has it exported
- **THEN** the resolved model carries the host's value in `key`

#### Scenario: Variable not passed
- **WHEN** the same fragment is resolved and `OPENAI_API_KEY` was not passed to the container
- **THEN** the resolver exits with an error that names `OPENAI_API_KEY` and writes no file for the affected model

#### Scenario: Catalog token
- **WHEN** the catalog is fetched from a private HTTPS location and the container is started with `-e CATALOG_TOKEN`
- **THEN** the token is used for the request and does not appear in any output or error message

### Requirement: Local catalog mount
A user SHALL be able to use a catalog from the host by mounting it into the container and pointing `catalog.location` at the mounted directory, with no network access.

#### Scenario: Catalog mounted beside the config
- **WHEN** the catalog directory is mounted at a path that `catalog.location` (relative to the project root, or absolute) names
- **THEN** that directory is used as is and nothing is fetched

### Requirement: Output file ownership
The documented invocation SHALL run the container as the host user (`--user "$(id -u):$(id -g)"`) so that generated files on the mounted output directory are owned by that user rather than root.

#### Scenario: Files owned by the invoking user
- **WHEN** the image is run with `--user "$(id -u):$(id -g)"` and a writable output mount
- **THEN** the generated files on the host are owned by the invoking user
