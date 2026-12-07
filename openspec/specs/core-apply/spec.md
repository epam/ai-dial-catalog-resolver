# core-apply Specification

## Purpose

Lets a resolver run push its resolved documents to a DIAL Core in dependency order, for testing and test environments. It is not meant for production.

## Requirements

### Requirement: Opt-in apply
The resolver SHALL push resolved documents to Core only when `apply.enabled` is `true` in the config or `--apply` is given. Otherwise it SHALL only write files. When it pushes, it SHALL print a notice that apply is for testing only.

#### Scenario: Off by default
- **WHEN** the config has no `apply` section and `--apply` is not given
- **THEN** files are written and no request is sent

#### Scenario: Enabled by flag
- **WHEN** `--apply` is given and `apply.url` and one credential are set
- **THEN** the files are written, the testing-only notice is printed and the documents are pushed

#### Scenario: Enabled by config
- **WHEN** `apply.enabled` is `true` and `apply.url` and one credential are set
- **THEN** the documents are pushed without `--apply`

#### Scenario: Missing URL or key
- **WHEN** apply is on and `apply.url` is not set, or neither `apply.apiKey` nor `apply.bearerToken` is set
- **THEN** the run fails before any request, naming the setting

#### Scenario: Validate
- **WHEN** apply is on and `--validate` is given
- **THEN** the run fails explaining that they cannot be combined

### Requirement: Output format independence
The pushed body SHALL be the resolved JSON document and SHALL NOT depend on `--format`. Terraform-only conversions SHALL NOT reach it, and a non-JSON format SHALL NOT be an error.

#### Scenario: Terraform format
- **WHEN** apply runs with `-f tf`
- **THEN** `.tf` files are written and the pushed bodies hold the unconverted resolved documents

### Requirement: No redirects
The resolver SHALL NOT follow an HTTP redirect from Core, so the API key or bearer token never goes to another address.

#### Scenario: Redirect answer
- **WHEN** Core answers a push with a redirect
- **THEN** the resource is reported failed with the status and no second request is made

### Requirement: Dry run
`--dry-run` SHALL print the ordered plan (kind, name, method, URL) and send nothing. The plan SHALL NOT contain bodies, headers or secret values.

#### Scenario: Plan only
- **WHEN** `--apply --dry-run` is given
- **THEN** the plan is printed in push order and no request is sent

### Requirement: Dependency order
Resources SHALL be pushed so that every resource comes after the resources it references in the same run. An Alias SHALL come after the Model, Application or ToolSet its `target.path` names when that resource is in the run. Among resources free to go next, the order SHALL be by kind (CatalogSchema, Role, Key, Model, Route, then the remaining kinds in registry order, Alias last) and then by name. A reference cycle SHALL be an error. A reference to a resource not in the run SHALL be accepted unchecked.

#### Scenario: Role before model
- **WHEN** a Model references a Role in the same run
- **THEN** the Role is pushed first

#### Scenario: Alias after its target
- **WHEN** Alias `fast` has `target: {path: models/gpt}` and Model `gpt` is in the run
- **THEN** Model `gpt` is pushed before Alias `fast`

#### Scenario: Deterministic ties
- **WHEN** two unrelated Models are pushed
- **THEN** they are pushed in name order on every run

#### Scenario: Cycle
- **WHEN** resources reference each other in a cycle
- **THEN** the run fails before any request, naming the cycle

#### Scenario: External reference
- **WHEN** a Model references a Role that is not in the run
- **THEN** the Model is pushed and the reference is not checked

### Requirement: Transports
The resolver SHALL push each resource with a per-resource `PUT` to Core's resource endpoint for its kind, using the document's `metadata.bucket` and `metadata.path`. When Core answers the first per-resource request as missing (404, 405 or 501), the resolver SHALL send the whole run through Core's admin apply batch endpoint as `{kind, name, spec}` manifests named `<collection>/<bucket>/<path>`. A push SHALL create or update, so a repeat run converges. Every request SHALL carry the configured credential as described in "Authentication".

#### Scenario: Per-resource push
- **WHEN** a Model named `m1` with `metadata.path: m1` is pushed with an API key
- **THEN** a `PUT` goes to `/v1/models/platform/m1` with the `Api-Key` header

#### Scenario: Nested path
- **WHEN** a Model has `metadata.path: openai/gpt-5`
- **THEN** a `PUT` goes to `/v1/models/platform/openai/gpt-5`

#### Scenario: Per-resource endpoint missing
- **WHEN** Core answers the first per-resource request with 404, 405 or 501
- **THEN** all resources are sent in one admin apply batch with the same credential header

#### Scenario: Repeat run
- **WHEN** the same output is pushed twice
- **THEN** the second run succeeds and changes nothing

### Requirement: Failure handling
When a push fails, the resolver SHALL keep pushing resources that do not depend on it, SHALL skip every resource that depends on it directly or transitively, SHALL print the applied, failed and skipped resources, and SHALL exit non-zero. When Core cannot be reached, it SHALL skip the resources left. It SHALL NOT roll back and SHALL NOT delete resources from Core.

#### Scenario: Dependent skipped
- **WHEN** a Role push fails and a Model references that Role
- **THEN** the Model is skipped, unrelated resources are still pushed and the exit code is non-zero

#### Scenario: Core unreachable
- **WHEN** Core cannot be reached after the retries
- **THEN** the resource being pushed is reported failed, the rest are skipped and the exit code is non-zero

#### Scenario: Summary
- **WHEN** any push fails
- **THEN** the output lists applied, failed and skipped resources

### Requirement: Connection behavior
The resolver SHALL time out each request after `apply.timeout` seconds (default 30) and SHALL retry connection errors and 502, 503 and 504 responses up to three times, and nothing else. It SHALL verify TLS certificates unless `apply.insecure` is `true`, which SHALL print a warning and affect only https. Plain `http://` SHALL be allowed, with a warning when the host is not local; the warning SHALL apply to both credential types.

#### Scenario: Other errors not retried
- **WHEN** Core answers 400
- **THEN** the resource is reported failed without a retry

#### Scenario: Insecure TLS
- **WHEN** `apply.insecure` is `true` and the URL is https
- **THEN** certificates are not verified and a warning is printed

#### Scenario: Remote http
- **WHEN** `apply.url` is `http://` with a non-local host
- **THEN** a warning is printed and the push proceeds

### Requirement: Secrets
The API key or bearer token SHALL be an `@{env.NAME}` reference in `apply.apiKey` or `apply.bearerToken`, never from the command line, and a literal value SHALL be an error. The credential, request bodies and headers SHALL NOT appear in any output, including errors; a reason taken from Core's answer SHALL have the credential masked.

#### Scenario: Literal key
- **WHEN** `apply.apiKey` is a literal string
- **THEN** the run fails before any request

#### Scenario: Error output
- **WHEN** a push fails
- **THEN** the message names the resource and status but holds no request body, header or credential

#### Scenario: Token echoed by Core
- **WHEN** a Core error body contains the bearer token
- **THEN** the reported reason shows `***` in its place

### Requirement: Authentication
Apply SHALL authenticate with exactly one of `apply.apiKey` (sent as `Api-Key`) or `apply.bearerToken` (sent as `Authorization: Bearer <token>`, with no `Api-Key` header). Each SHALL be an `@{env.NAME}` reference, never the value; a literal SHALL be an error. Setting both, or neither, SHALL be an error before any request. An unset or empty variable SHALL be an error naming the setting. The resolver SHALL forward a bearer token unchanged and SHALL NOT decode or verify it.

#### Scenario: Bearer token
- **WHEN** `apply.bearerToken` is `@{env.CORE_TOKEN}` and the variable is set
- **THEN** every request carries `Authorization: Bearer <value>` and no `Api-Key` header

#### Scenario: Both credentials
- **WHEN** `apply.apiKey` and `apply.bearerToken` are both set
- **THEN** the run fails before any request, saying to set only one

#### Scenario: Literal token
- **WHEN** `apply.bearerToken` is not an `@{env.NAME}` reference
- **THEN** the run fails saying it must be a reference, never the token itself

#### Scenario: Empty variable
- **WHEN** the referenced variable is unset or empty
- **THEN** the run fails before any request, naming the setting

### Requirement: Alias push
An Alias SHALL be pushed with a `PUT` to `/v1/aliases/<bucket>/<path>` using its `metadata`, with Core's own document as the body. The admin apply batch fallback SHALL send it as `{kind: Alias, name, spec}` named `aliases/<bucket>/<path>`, and a Core that rejects the kind SHALL have its error reported as that resource's failure.

#### Scenario: Per-resource push
- **WHEN** an Alias with `metadata: {bucket: public, path: fast}` is pushed
- **THEN** a `PUT` goes to `/v1/aliases/public/fast`

#### Scenario: Batch rejects the kind
- **WHEN** the batch fallback is used and Core answers `Unknown kind: Alias` for an alias
- **THEN** the alias is reported as failed with Core's message and the other resources are unaffected
