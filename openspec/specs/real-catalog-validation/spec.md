# real-catalog-validation Specification

## Purpose
Keeps the resolver checked against the public resource catalog it uses by default, so breakage on real resources is found in CI rather than by consumers.

## Requirements

### Requirement: Opt-in real catalog test
The test that resolves the public `epam/ai-dial-resource-catalog` SHALL carry the `real_catalog` marker and SHALL be deselected by default. The default test run SHALL NOT touch the network for it.

#### Scenario: Default run
- **WHEN** the default test command runs
- **THEN** no real catalog test is selected and no connection to the public catalog is made

#### Scenario: Explicit run
- **WHEN** the tests are run with `-m real_catalog`
- **THEN** the real catalog test runs

### Requirement: Catalog's own configuration
The test SHALL fetch the catalog's `development` branch (or the ref named by the workflow input) over HTTPS with the resolver's own catalog fetcher, and SHALL resolve it with the catalog's own `ci/resolve.yaml` unchanged, with validation set to `error` by that file. It SHALL add no resolver configuration of its own, other than the output directory variable.

#### Scenario: Catalog config used
- **WHEN** the test runs
- **THEN** the resolver is run from the fetched checkout with that checkout's `ci/resolve.yaml`

### Requirement: Clean resolve in every format
For each of `json`, `yaml` and `tf.json`, the resolve SHALL exit with code zero and write nothing to standard error.

#### Scenario: Valid catalog
- **WHEN** every resource in the catalog passes validation
- **THEN** each format resolves with exit code zero and empty standard error

#### Scenario: Invalid resource
- **WHEN** a resource fails validation
- **THEN** the test fails and shows the resolver's message

### Requirement: Output completeness
For each format the test SHALL require at least one output file for each of the kinds Model, Application, ToolSet and ApplicationTypeSchema, and SHALL require the same number of output files across the formats. It SHALL NOT hardcode file counts.

#### Scenario: A kind is missing
- **WHEN** a format yields no file for one of the four kinds
- **THEN** the test fails naming the kind and format

#### Scenario: Formats disagree
- **WHEN** two formats yield different numbers of files
- **THEN** the test fails

### Requirement: No allowlist
The test SHALL NOT skip or tolerate individual failing resources. A failure caused by a wrong or too strict schema SHALL be fixed in the resolver; any other failure is a catalog defect to report.

#### Scenario: Known catalog defect
- **WHEN** the catalog has a resource that is invalid
- **THEN** the test fails until the catalog is fixed

### Requirement: Workflow
`.github/workflows/catalog-validation.yml` SHALL run the `real_catalog` tests on pull requests, on a daily schedule and on manual dispatch with a `ref` input (default `development`). It SHALL NOT use `continue-on-error` and SHALL NOT be configured as a required check.

#### Scenario: Failure visible
- **WHEN** the real catalog test fails
- **THEN** the workflow run is shown as failed and merging is not blocked by it

### Requirement: Safe fetching
The fetch SHALL stay HTTPS only, SHALL NOT put a token in a URL, command line or message, and tests other than the `real_catalog` one SHALL NOT use the real default location.

#### Scenario: Default suite
- **WHEN** the default suite fetches a catalog
- **THEN** it is served from localhost fixtures
