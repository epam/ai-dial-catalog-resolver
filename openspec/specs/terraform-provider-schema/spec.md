# terraform-provider-schema Specification

## Purpose

Lets a consumer point the Terraform renderer at the provider's own schema export, so key naming and pass-through of free-form values follow the provider as it changes, without a resolver release.

## Requirements

### Requirement: Schema source setting
The `terraform` block SHALL accept an optional `schema` setting naming a provider schema export, as a local file path or an HTTPS URL. A relative path SHALL resolve from the project root, like every other path in the config. When the setting is absent, the renderer SHALL use its built-in rules and perform no file or network access for it.

#### Scenario: Relative path
- **WHEN** the config sets `terraform.schema: ./tf-schema.json`
- **THEN** the file is read from under the project root

#### Scenario: HTTPS URL
- **WHEN** the config sets `terraform.schema` to an `https://` URL
- **THEN** the schema is downloaded once per run and used for every resource rendered in that run

#### Scenario: Setting absent
- **WHEN** the config has no `terraform.schema`
- **THEN** output is produced from the built-in rules alone

#### Scenario: Non-Terraform formats
- **WHEN** the output format is `json` or `yaml`
- **THEN** the setting is ignored and the schema is not loaded

### Requirement: Remote schema transport
A remote schema SHALL be fetched only over HTTPS, with the same transport rules as a remote catalog. Plain HTTP, and redirects to a non-HTTPS URL, SHALL be refused. No error message SHALL contain credentials embedded in a URL.

#### Scenario: Plain HTTP refused
- **WHEN** `terraform.schema` is an `http://` URL
- **THEN** the run fails with an error saying only HTTPS is supported

#### Scenario: Credentials masked
- **WHEN** a URL with embedded credentials cannot be downloaded
- **THEN** the error message shows the URL with the credentials masked

### Requirement: Resource lookup
The renderer SHALL take attributes from the schema's `resource_schemas` entry whose name equals the resource type being rendered (the kind's resource type), and SHALL NOT use `data_source_schemas`. If no provider defines that resource type, or more than one does, the run SHALL fail.

#### Scenario: Role uses its own resource type
- **WHEN** a role is rendered with the default resource type `aidial_role`
- **THEN** attributes come from `resource_schemas.aidial_role`, not from the data source of the same name

#### Scenario: Resource missing
- **WHEN** the schema has no `resource_schemas` entry for the configured resource type
- **THEN** the run fails with an error naming the resource type

#### Scenario: Ambiguous resource
- **WHEN** two providers in the schema both define the resource type
- **THEN** the run fails with an error naming both providers

### Requirement: Explicit schema fails loudly
When `terraform.schema` is set, a schema that cannot be read, downloaded or parsed, or that is not a provider schema export, SHALL fail the run. The renderer SHALL NOT fall back to the built-in rules in that case.

#### Scenario: File missing
- **WHEN** `terraform.schema` names a file that does not exist
- **THEN** the run fails with an error naming the path

#### Scenario: Download fails
- **WHEN** the URL returns an HTTP error
- **THEN** the run fails with the status and the masked URL

#### Scenario: Not a schema
- **WHEN** the file is valid JSON without `provider_schemas`
- **THEN** the run fails with an error saying it is not a provider schema export

### Requirement: Attribute types drive conversion
For a key the schema describes, the renderer SHALL write the schema's attribute name, and SHALL decide the value's treatment from the attribute's type. A key matches an attribute by its exact name first, then by its snake_case form. A `map` or `dynamic` attribute SHALL have its contents passed through unchanged at every depth, except the `if_true` and `if_false` attributes of a conditional price, whose contents hold the rate's own fields and SHALL have their field names converted at every depth. An object or nested attribute SHALL have its fields converted by the same rules against its own attributes. For a nested attribute in `map` nesting mode, the map's own keys SHALL be kept as given and each value converted against the nested attributes. List and set nesting SHALL apply the nested attributes to every element. Any other attribute is a leaf and its value is unchanged.

#### Scenario: Free-form map
- **WHEN** a spec has `upstreams[0].extraData` with keys `awsRegion` and `Role-ARN`
- **THEN** the output attribute is `extra_data` and its keys are unchanged

#### Scenario: Dynamic attribute
- **WHEN** a spec has `defaults` with nested camelCase keys and the schema types `defaults` as `dynamic`
- **THEN** the contents are unchanged at every depth

#### Scenario: Conditional price branch
- **WHEN** a spec has `pricing.completion.ifFalse` holding `test`, `ifTrue` and `ifFalse`, and the schema types `if_false` as `dynamic`
- **THEN** the output has `if_false` holding `test`, `if_true` and `if_false`

#### Scenario: Map nesting keeps keys
- **WHEN** a spec has `interfaces.anthropicMessages.baseUrl` and the schema types `interfaces` as a nested attribute in `map` nesting mode with a `base_url` attribute
- **THEN** the output has `interfaces.anthropicMessages.base_url`

#### Scenario: Attribute spelled by the provider
- **WHEN** a spec has `pricing.cacheRead` and the schema's `pricing` attribute lists `cache_read`
- **THEN** the output attribute is `cache_read`

#### Scenario: Exact name wins
- **WHEN** a spec's `features` already use snake_case keys that the schema lists
- **THEN** the keys are written unchanged

### Requirement: Unknown keys are tolerated
A key the schema does not describe SHALL be written in snake_case, with its contents treated by the built-in rules, and SHALL NOT fail the run. The run SHALL write one warning to stderr listing the paths the schema did not describe, once per run.

#### Scenario: New catalog field
- **WHEN** a spec has a field `newFlagEnabled` that the schema's resource lacks
- **THEN** the output has `new_flag_enabled`, the run succeeds, and the warning lists the field's path

#### Scenario: Unknown free-form container
- **WHEN** an unknown key is named `extraData` or `secretExtraData`
- **THEN** its key is snake_cased and its contents are passed through unchanged

#### Scenario: No warning when schema covers everything
- **WHEN** every key in every rendered resource is described by the schema
- **THEN** no warning is written
