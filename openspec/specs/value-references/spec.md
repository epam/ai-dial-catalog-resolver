# value-references Specification

## Purpose

Lets consumers fill resolved models and roles from environment variables and from other fields of the same document, using a syntax distinct from other templating tools so downstream placeholders survive resolution.

## Requirements

### Requirement: Environment variable references
The resolver SHALL replace `@{env.NAME}` in any string value of a resolved resource document, of any kind, with the value of environment variable `NAME`, where `NAME` matches `[A-Za-z_][A-Za-z0-9_]*`.

#### Scenario: Variable is set
- **WHEN** a model string value is `Bearer @{env.API_KEY}` and `API_KEY` is `abc`
- **THEN** the written output contains `Bearer abc`

#### Scenario: Variable is unset
- **WHEN** a document references `@{env.MISSING}` and `MISSING` is not set
- **THEN** the resolver fails with an error naming the variable and the kind and name of the document that referenced it, and writes no output for that document

#### Scenario: Variable set to an empty string
- **WHEN** `@{env.EMPTY}` is referenced and `EMPTY` is set to an empty string
- **THEN** the reference is replaced with an empty string and no error is raised

#### Scenario: Value is not re-expanded
- **WHEN** an environment variable's value itself contains `@{spec.name}`
- **THEN** the output contains that text literally

### Requirement: Same-document field references
The resolver SHALL replace `@{<path>}` in any string value with the value of the field at dotted `<path>`, resolved against the final merged document, where `<path>` does not start with `env.`.

#### Scenario: Reference to a sibling field
- **WHEN** a model document has `spec.displayName: GPT` and another string is `@{spec.displayName} (prod)`
- **THEN** that string is written as `GPT (prod)`

#### Scenario: Reference sees merged values
- **WHEN** a catalog value is overridden by a consumer override and a string references it
- **THEN** the reference resolves to the overridden value

#### Scenario: Reference chain
- **WHEN** field A is `@{b}` and field `b` is `@{c}` and `c` is `x`
- **THEN** A resolves to `x`

#### Scenario: Whole-string reference keeps scalar type
- **WHEN** a string value is exactly `@{spec.maxTokens}` and that field is the integer `4096`
- **THEN** the written value is the integer `4096`

#### Scenario: Embedded reference to a non-string scalar
- **WHEN** a string is `max-@{spec.maxTokens}` and that field is the integer `4096`
- **THEN** the written value is the string `max-4096`

#### Scenario: Missing target
- **WHEN** a string references `@{spec.doesNotExist}`
- **THEN** the resolver fails with an error naming the path and the referencing document

#### Scenario: Non-scalar target
- **WHEN** a string references a field whose value is a map or list
- **THEN** the resolver fails with an error naming the path

#### Scenario: Cycle
- **WHEN** field A is `@{b}` and field `b` is `@{a}`
- **THEN** the resolver fails with an error that identifies the cycle

### Requirement: Expansion at output stage
The resolver SHALL expand references after group and override merging and before a document is written, for every kind and every output format.

#### Scenario: Override supplies the referenced value
- **WHEN** a group fragment contains `@{env.REGION}` and a consumer override sets another string using it
- **THEN** both are expanded in the single final document, not at merge time

#### Scenario: Every output format
- **WHEN** a document containing references is written as `json`, `yaml`, `tf` or `tf.json`
- **THEN** the references are already expanded in the content of each

#### Scenario: Roles
- **WHEN** a Role document contains `@{env.NAME}` or a field reference
- **THEN** it is expanded against that role document, with the same rules and errors as for every other kind

### Requirement: Escaping
The resolver SHALL emit a literal `@{` for each `@@{` in a string value, without expanding the text that follows.

#### Scenario: Escaped reference
- **WHEN** a string is `@@{env.KEEP}`
- **THEN** the output is `@{env.KEEP}` and no environment lookup occurs

### Requirement: Foreign placeholders pass through
The resolver SHALL leave text that is not a `@{...}` reference unchanged, including `${...}`, `{{...}}`, `%{...}` and `{...}` placeholders, and SHALL NOT treat `{env}` or `{spec.overrideName}` specially in any model field.

#### Scenario: Downstream placeholders preserved
- **WHEN** a string is `${var.region}/{{ .Values.name }}`
- **THEN** the output string is identical, and the resolver does not read the environment for it

#### Scenario: Legacy secret syntax no longer expanded
- **WHEN** a string is `${env.API_KEY}`
- **THEN** it is written unchanged, even if `API_KEY` is set

#### Scenario: Former endpoint placeholders not expanded
- **WHEN** `spec.endpoint` or an `upstreams[].endpoint` is `https://{env}.example/{spec.overrideName}`
- **THEN** it is written unchanged

#### Scenario: Override name through a reference
- **WHEN** `spec.endpoint` is `https://proxy/@{spec.overrideName}` and `spec.overrideName` is `gpt-5`
- **THEN** it is written as `https://proxy/gpt-5`

### Requirement: Malformed references fail loudly
The resolver SHALL fail with an error for a `@{` that is not closed by `}` or whose body is empty or not a valid path or `env.NAME`.

#### Scenario: Unterminated reference
- **WHEN** a string contains `@{spec.name` with no closing brace
- **THEN** the resolver fails with an error identifying the document and string

#### Scenario: Empty reference
- **WHEN** a string contains `@{}`
- **THEN** the resolver fails with an error

### Requirement: Endpoint template setting rejected
The resolver SHALL fail with an error naming the `endpointTemplate` key when the config sets it, and SHALL NOT ignore it silently.

#### Scenario: Removed key present
- **WHEN** the config sets `endpointTemplate`
- **THEN** the resolver fails before writing output, naming the key and suggesting a group fragment that sets `spec.endpoint`

#### Scenario: Key absent
- **WHEN** the config does not set `endpointTemplate`
- **THEN** resolution proceeds as before

### Requirement: Run references rejected
The resolver SHALL fail with an error for any `@{run.<name>}` reference, in a document or a config setting, naming the reference and the place it appears and saying that `@{run.env}` was removed in favour of a literal value or `@{env.NAME}`. A document field named `run` SHALL NOT be reachable through `@{run.<name>}`.

#### Scenario: Former environment name in model data
- **WHEN** a model string is `https://@{run.env}.example/v1`
- **THEN** the run fails with an error naming `@{run.env}`, the model, and the replacements

#### Scenario: Former environment name in a setting
- **WHEN** `output.path` is `resolved/@{run.env}/`
- **THEN** the run fails before writing output, naming `output.path`

#### Scenario: Document field named run
- **WHEN** a document has a top-level field `run` with a key `env` and a string contains `@{run.env}`
- **THEN** the run fails as for any other `@{run.*}` reference

### Requirement: References in path settings
The resolver SHALL expand `@{...}` references in `resourcesPath` and `output.path`, where `@{env.NAME}` is available.

#### Scenario: Default paths
- **WHEN** the config sets no `resourcesPath` or `output.path`
- **THEN** resource documents are read from `resources/` and output is written to `resolved/`, both under the project root

#### Scenario: Explicit path with the environment name
- **WHEN** the `dev` config sets `output.path` to `out/dev/`, or to `@{env.OUT_DIR}/` with `OUT_DIR` set to `out/dev`
- **THEN** output is written under `out/dev/`

#### Scenario: Unset variable in a setting
- **WHEN** a config setting references `@{env.MISSING}` and `MISSING` is unset
- **THEN** the resolver fails with an error naming the variable and the setting

### Requirement: Legacy path placeholders rejected
The resolver SHALL fail with an error naming the setting and the replacement when `resourcesPath` or `output.path` contains `{env}`, `{name}`, `{spec.overrideName}`, `{bucket}` or `{path}`.

#### Scenario: Old environment placeholder
- **WHEN** `output.path` is `resolved/{env}/`
- **THEN** the resolver fails before writing output, naming `output.path` and suggesting a literal environment name or `@{env.NAME}`

#### Scenario: Not a legacy setting
- **WHEN** a model string contains `{env}`
- **THEN** it is written unchanged, as for any foreign placeholder
