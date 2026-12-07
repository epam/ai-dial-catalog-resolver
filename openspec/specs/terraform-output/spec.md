# terraform-output Specification

## Purpose

Defines how the Terraform renderers write resolved model strings, so a consumer can pass Terraform expressions through a model and get the same meaning in both `tf` and `tf.json`.

## Requirements

### Requirement: Interpolation sequences pass through
The `tf` renderer SHALL write `${` and `%{` in a string value unchanged, so Terraform evaluates them, and SHALL treat `tf` and `tf.json` output alike.

#### Scenario: Variable reference
- **WHEN** a string value is `${var.ai_proxy_key}`
- **THEN** the `tf` output contains `"${var.ai_proxy_key}"` and the `tf.json` output contains the same string

#### Scenario: Embedded interpolation
- **WHEN** a string value is `Bearer ${var.token}`
- **THEN** both formats contain `Bearer ${var.token}` unchanged

#### Scenario: Template directive
- **WHEN** a string value is `%{if var.on}x%{endif}`
- **THEN** the `tf` output contains it unchanged

### Requirement: Literal interpolation escape
The `tf` renderer SHALL write `$${` and `%%{` in a string value unchanged, which Terraform reads as the literal text `${` and `%{`.

#### Scenario: Literal dollar-brace
- **WHEN** a string value is `$${not_evaluated}`
- **THEN** the `tf` output contains `$${not_evaluated}`

#### Scenario: Both formats
- **WHEN** a string value is `$${not_evaluated}`
- **THEN** the `tf.json` output contains the same string

### Requirement: Other string escaping retained
The `tf` renderer SHALL keep escaping backslash, double quote, newline, carriage return and tab in string values and attribute keys, and SHALL keep escaping `${` and `%{` in attribute keys.

#### Scenario: Quote and backslash
- **WHEN** a string value is `say "hi" \ done`
- **THEN** the `tf` output escapes the quote and the backslash

#### Scenario: Key with interpolation
- **WHEN** an attribute key contains `${`
- **THEN** the `tf` output escapes it as `$${`

### Requirement: Built-in field name conversion
Without a provider schema, the Terraform renderers SHALL convert field names to snake_case, and SHALL pass the contents of `features`, `defaults`, `defaultHeaders`, `extraData` and `secretExtraData` through unchanged at every depth, while still converting those keys themselves (`extraData` becomes `extra_data`). The keys of `interfaces` SHALL be kept as given and the fields of each value converted.

#### Scenario: Free-form container contents
- **WHEN** an upstream has `extraData` with a key `awsRegion`
- **THEN** the output has `extra_data` containing `awsRegion` unchanged

#### Scenario: Secret extra data
- **WHEN** an upstream has `secretExtraData` with a key `apiToken`
- **THEN** the output has `secret_extra_data` containing `apiToken` unchanged

#### Scenario: Interface identifiers
- **WHEN** a spec has `interfaces.anthropicMessages.baseUrl`
- **THEN** the output has `interfaces.anthropicMessages.base_url`

### Requirement: Cache pricing names
The Terraform renderers SHALL write `pricing.cacheRead` and `pricing.cacheWrite` as `cache_read` and `cache_write`, with or without a provider schema, as rate objects (see "Prices are rate objects"), and SHALL keep the price values as strings.

#### Scenario: Cache prices
- **WHEN** a spec has `pricing: {unit: token, cacheRead: "1e-7", cacheWrite: "2e-7"}`
- **THEN** the output has `cache_read = { rate = "1e-7" }` and `cache_write = { rate = "2e-7" }`

### Requirement: References between resources are linked
In `tf` and `tf.json` output, a value in a reference field SHALL be written as a link to the matching resolved resource's attribute when this run produced that resource. The reference fields are `catalogSchemaId` and `userRoles` of a Model, an Application, a ToolSet and an Interceptor (a Model's and a Route's `userRoles` included; Route has no `catalogSchemaId`), an Application's `applicationTypeSchemaId`, an Alias's `userRoles`, and a Key's `roles` and `role`. `json` and `yaml` output SHALL be unchanged.

#### Scenario: Model links to its schema
- **WHEN** model `alpha.chat` has `catalogSchemaId` equal to the `$id` of resolved CatalogSchema `basic`
- **THEN** the `tf` output has `catalog_schema_id = aidial_catalog_schema.basic.schema_id` with no quotes

#### Scenario: Key links to its role
- **WHEN** a Key has `roles: [user]` and Role `user` is resolved
- **THEN** the `tf` output has `roles = [aidial_role.user.name]`

#### Scenario: Application links to its type schema
- **WHEN** an Application has `applicationTypeSchemaId` equal to the `$id` of resolved ApplicationTypeSchema `quick`
- **THEN** the `tf` output has `application_type_schema_id = aidial_application_type_schema.quick.schema_id`

#### Scenario: Plain formats unchanged
- **WHEN** the same run writes `json` or `yaml`
- **THEN** `catalogSchemaId` and `roles` are the original strings

### Requirement: Link spelling in Terraform JSON
In `tf.json`, a link SHALL be written as a string holding the Terraform expression in `${...}`, so Terraform reads it as the same link as in `tf`.

#### Scenario: Schema link in Terraform JSON
- **WHEN** the model from the schema link scenario is rendered to `tf.json`
- **THEN** `catalog_schema_id` is `"${aidial_catalog_schema.basic.schema_id}"`

### Requirement: Unmatched references stay literal
A reference field value that matches no resource resolved in this run SHALL be written as an ordinary string, with no warning and no error.

#### Scenario: Schema managed elsewhere
- **WHEN** a model's `catalogSchemaId` matches no resolved CatalogSchema
- **THEN** the output has the string unchanged and the run succeeds with no message about it

### Requirement: Lists link per element
In a list reference field, each element SHALL be matched on its own. Elements that match SHALL be links and the rest SHALL stay strings, in the original order.

#### Scenario: Linked and literal together
- **WHEN** a Route has `userRoles: [user, external]` and only Role `user` is resolved
- **THEN** the `tf` output has `user_roles = [aidial_role.user.name, "external"]` and the `tf.json` output has `["${aidial_role.user.name}", "external"]`

### Requirement: Dependency cycles are an error
When the links between resolved resources form a cycle, the run SHALL fail before writing output, with an error that names the resources in the cycle. A cycle SHALL NOT be broken by dropping a link.

#### Scenario: Two resources link to each other
- **WHEN** resource A links to resource B and B links to A
- **THEN** the run fails naming both, and no output file is written

### Requirement: Linking can be turned off
When `terraform.linkReferences` is `false`, `tf` and `tf.json` output SHALL be exactly what it was before linking existed: every reference field is a string, and no cycle check runs.

#### Scenario: Setting off
- **WHEN** `terraform.linkReferences` is `false` and a model's `catalogSchemaId` matches a resolved schema
- **THEN** the output has the `catalogSchemaId` string

### Requirement: Names and provider schema rules still apply
Linking SHALL NOT change which attribute names are written or how they are converted. With `terraform.schema` set, a link SHALL be written for a reference field the provider schema describes as a string or a set of strings.

#### Scenario: Field names unchanged
- **WHEN** a model with a link is rendered, with or without `terraform.schema`
- **THEN** the attribute is still named `catalog_schema_id`

### Requirement: Resource types
Each document SHALL be rendered as its kind's resource type from the published `epam/aidial` provider: `aidial_model` for Model, `aidial_role` for Role, `aidial_catalog_schema` for CatalogSchema, `aidial_key` for Key, `aidial_route` for Route, `aidial_application_type_schema` for ApplicationTypeSchema, `aidial_application` for Application, `aidial_toolset` for ToolSet, `aidial_interceptor` for Interceptor, `aidial_translator` for Translator and `aidial_alias` for Alias. The type SHALL NOT be configurable.

#### Scenario: Model
- **WHEN** a model is rendered to `tf`
- **THEN** the output starts with `resource "aidial_model" "<label>" {`

#### Scenario: Role
- **WHEN** a role is rendered to `tf.json`
- **THEN** the document's `resource` key contains `aidial_role`

#### Scenario: Catalog schema and application type schema
- **WHEN** a CatalogSchema and an ApplicationTypeSchema are rendered to `tf`
- **THEN** their outputs start with `resource "aidial_catalog_schema" "<label>" {` and `resource "aidial_application_type_schema" "<label>" {`

#### Scenario: Key and route
- **WHEN** a Key and a Route are rendered to `tf`
- **THEN** their outputs start with `resource "aidial_key" "<label>" {` and `resource "aidial_route" "<label>" {`

#### Scenario: Application, toolset, interceptor, translator and alias
- **WHEN** one of each is rendered to `tf`
- **THEN** their outputs start with `resource "aidial_application" "<label>" {`, `resource "aidial_toolset" "<label>" {`, `resource "aidial_interceptor" "<label>" {`, `resource "aidial_translator" "<label>" {` and `resource "aidial_alias" "<label>" {`

### Requirement: Name attribute not written
A model, role or route SHALL be written without a `name` attribute, because the provider computes it (DIAL Core derives it from the path). A `name` in the document's `spec` SHALL NOT be written.

#### Scenario: Name in the spec
- **WHEN** a Model whose `spec` has `name: from-spec` is rendered to `tf`
- **THEN** the resource has no `name` attribute

### Requirement: How a reference finds a resource
A schema reference SHALL match a resolved CatalogSchema by the schema's `$id` after `@{...}` expansion. A role reference SHALL match a resolved Role by its document name or by `roles/<bucket>/<path>` from its `metadata`.

#### Scenario: Schema id with an expanded variable
- **WHEN** a CatalogSchema `$id` is `@{env.SCHEMA_BASE}/basic`, `SCHEMA_BASE` is `https://s.example.com` and a model's `catalogSchemaId` is `https://s.example.com/basic`
- **THEN** the model links to that schema

#### Scenario: Role by document name
- **WHEN** Role document `user` is resolved and a Key has `roles: [user]`
- **THEN** the Key links to `aidial_role.user.name`

#### Scenario: Role by its path name
- **WHEN** Role document `user` has `metadata.path: team.user` and a Key has `roles: [roles/platform/team.user]`
- **THEN** the Key links to `aidial_role.user.name`

### Requirement: Upstream authentication attributes
In `tf` and `tf.json` output, an upstream's `authType` given as an object SHALL be written as `auth_type` (the object's `type`) and `auth_header_name` (its `headerName`), with or without a provider schema; an absent or null part SHALL be omitted. An `authType` given as a string SHALL be written as `auth_type` unchanged. `json` and `yaml` output SHALL keep `authType` as authored. This SHALL apply to Model and Route upstreams.

#### Scenario: Custom header
- **WHEN** an upstream has `authType: {type: CUSTOM_HEADER, headerName: X-Api-Key}`
- **THEN** the output upstream has `auth_type = "CUSTOM_HEADER"` and `auth_header_name = "X-Api-Key"` and no `auth_type` object

#### Scenario: Legacy string
- **WHEN** an upstream has `authType: BEARER`
- **THEN** the output upstream has `auth_type = "BEARER"` and no `auth_header_name`

#### Scenario: Other formats unchanged
- **WHEN** the same document is resolved to `json` or `yaml`
- **THEN** `authType` is written exactly as authored

### Requirement: Conditional price names
The Terraform renderers SHALL write the fields of a conditional price (`rate`, `test`, `ifTrue`, `ifFalse`) as `rate`, `test`, `if_true` and `if_false` at every nesting depth, with or without a provider schema, and SHALL keep the prices themselves as strings.

#### Scenario: Nested condition
- **WHEN** `pricing.completion` has `ifFalse` holding another `test`, `ifTrue` and `ifFalse`
- **THEN** every level in the output uses `if_true` and `if_false`

#### Scenario: Same output with a schema
- **WHEN** the same document is rendered with the provider 0.3.0 schema, which types the branches as `dynamic`
- **THEN** the output equals the output without a schema

### Requirement: Prices are rate objects
In `tf` and `tf.json` output, `pricing.prompt`, `pricing.completion`, `pricing.cacheRead` and `pricing.cacheWrite` given as a scalar SHALL be written as an object with the attribute `rate` holding the value as a string (`prompt = { rate = "0.1" }`), with or without a provider schema, because the provider takes a rate object there. A value already given as an object (a conditional price) SHALL be converted as written, and a null SHALL stay null. The branches `ifTrue` and `ifFalse` of a conditional price SHALL stay as given. `json` and `yaml` output SHALL keep the authored scalar.

#### Scenario: Flat price
- **WHEN** a Model has `pricing: {unit: token, prompt: "0.1", cacheRead: "1e-7"}`
- **THEN** the output has `prompt = { rate = "0.1" }` and `cache_read = { rate = "1e-7" }`, and `unit = "token"` unchanged

#### Scenario: Conditional price untouched
- **WHEN** `pricing.completion` is `{test: {...}, ifTrue: "0.2", ifFalse: "0.1"}`
- **THEN** the output has `completion` with `test`, `if_true = "0.2"` and `if_false = "0.1"` and no `rate`

#### Scenario: Other formats unchanged
- **WHEN** the same document is resolved to `json`
- **THEN** `pricing.prompt` is the string `"0.1"`

### Requirement: Alias target link
In `tf` and `tf.json` output, an Alias's `target.path` of the form `<collection>/<name>`, where `<collection>` is `models`, `applications` or `toolsets` and `<name>` is the document name or the `metadata.path` of a resolved Model, Application or ToolSet of this run (the path winning when both match), SHALL be written as a template string around that resource's `api_name` attribute, for example `"models/${aidial_model.gpt.api_name}"`. A `target.path` that matches no resolved resource SHALL stay a literal string. The link SHALL take part in cycle detection and in `apply` ordering. `json` and `yaml` output SHALL be unchanged.

#### Scenario: Alias to a resolved model
- **WHEN** Alias `fast` has `target: {path: models/gpt}` and Model `gpt` is resolved
- **THEN** the `tf` output has `target_path = "models/${aidial_model.gpt.api_name}"`

#### Scenario: Alias to a model outside the run
- **WHEN** Alias `fast` has `target: {path: models/other}` and no Model `other` is resolved
- **THEN** `target_path = "models/other"` is written as a literal string

#### Scenario: Terraform JSON
- **WHEN** the same Alias is written as `tf.json`
- **THEN** `target_path` is the string `models/${aidial_model.gpt.api_name}`

### Requirement: How an application type schema is found
An `applicationTypeSchemaId` reference SHALL match a resolved ApplicationTypeSchema by the schema's `$id` after `@{...}` expansion.

#### Scenario: Id with an expanded variable
- **WHEN** an ApplicationTypeSchema `$id` is `@{env.SCHEMA_BASE}/quick`, `SCHEMA_BASE` is `https://s.example.com` and an Application's `applicationTypeSchemaId` is `https://s.example.com/quick`
- **THEN** the Application links to that schema

### Requirement: Model provider attribute
In `tf` and `tf.json` output, a Model's `provider` SHALL be written as `provider_name`, with or without a provider schema. `json` and `yaml` output SHALL keep `provider` as authored.

#### Scenario: Provider renamed
- **WHEN** a Model has `provider: openai`
- **THEN** the Terraform output has `provider_name = "openai"` and no `provider`

#### Scenario: Other formats unchanged
- **WHEN** the same Model is resolved to `json` or `yaml`
- **THEN** `provider` is written exactly as authored

### Requirement: Role share counters are JSON-encoded
In `tf` and `tf.json` output, each value of a Role's `share` SHALL be written as a JSON-encoded string (`jsonencode({...})` in HCL), as each value of `limits` is, because the provider takes both as maps of JSON-encoded strings. `json` and `yaml` output SHALL keep `share` as authored.

#### Scenario: Share in HCL
- **WHEN** a Role has `share: {someapp: {minute: 10}}`
- **THEN** the `tf` output writes `someapp = jsonencode({...})`

#### Scenario: Share in Terraform JSON
- **WHEN** the same Role is rendered as `tf.json`
- **THEN** `share.someapp` is the string `{"minute": 10}`
