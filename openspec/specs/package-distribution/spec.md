# package-distribution Specification

## Purpose

Defines how the resolver is distributed as a Python package: the commands it installs, where its version comes from, and what the built artifacts contain.

## Requirements

### Requirement: Console script and module entry point
Installing the package SHALL provide the `ai-dial-catalog-resolver` command, and `python -m ai_dial_catalog_resolver` SHALL behave identically, both accepting the resolver's CLI arguments.

#### Scenario: Installed command
- **WHEN** the package is installed and the user runs `ai-dial-catalog-resolver --version`
- **THEN** the installed package version is printed and the exit status is zero

#### Scenario: Module invocation
- **WHEN** the user runs `python -m ai_dial_catalog_resolver --config dev.yaml`
- **THEN** the run is identical to `ai-dial-catalog-resolver --config dev.yaml`

### Requirement: Single-source version
The version SHALL be written once, in `pyproject.toml`. The reported version (`--version`, `__version__`) SHALL be the installed package's version, and `0+unknown` when the package is not installed.

#### Scenario: Version follows the project file
- **WHEN** `pyproject.toml` version is changed and the package is reinstalled
- **THEN** `--version` and `__version__` report the new version with no other file edited

#### Scenario: Not installed
- **WHEN** the modules are imported from a source tree without an installed distribution
- **THEN** `__version__` is `0+unknown`

### Requirement: Wheel contents
The wheel SHALL contain only the `ai_dial_catalog_resolver` package, including every generated JSON Schema, and SHALL declare the console script. It SHALL NOT contain tests, tools, the schema overlay, docs or Core dev files.

#### Scenario: Schemas shipped
- **WHEN** the wheel is built and inspected
- **THEN** every `schemas/*.json` (including `meta.json`) is present inside the package and `--print-schema role` works from a clean install of the wheel

#### Scenario: Dev files excluded
- **WHEN** the wheel is built and inspected
- **THEN** no path under `tests/`, `tools/`, `overlay/`, `dial-core/`, `docs/` or `openspec/` is present

### Requirement: Source distribution contents
The sdist SHALL contain the package sources, `README.md`, `LICENSE`, `pyproject.toml` and `tests/`, and SHALL NOT contain `dial-core/`, `openspec/`, `docs/` or `.devcontainer/`.

#### Scenario: Sdist inspected
- **WHEN** the sdist is built and listed
- **THEN** the required files are present and the excluded directories are absent

### Requirement: Package metadata
The project metadata SHALL name the license, authors, keywords, classifiers, the supported Python range (`>=3.14,<3.16`) and project URLs (homepage, source, issues), so the built artifacts pass metadata validation.

#### Scenario: Metadata check
- **WHEN** `make dist` builds the artifacts
- **THEN** both artifacts pass the metadata validation step
