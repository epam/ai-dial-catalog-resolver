# resource-kinds Specification

## Purpose

Defines the resource kinds the resolver supports (Model, Role, CatalogSchema, Key, Route and the Core-only kinds), the fields and checks each kind has, and which kinds have a Terraform resource.

## Requirements

### Requirement: CatalogSchema kind
`kind: CatalogSchema` SHALL use the config section `catalogSchemas` and the Terraform resource `aidial_catalog_schema`, with the placement rules of the `platform` kinds (`metadata.bucket` optional, default `platform`; `metadata.path` required). Its `spec` SHALL be a JSON Schema with a non-blank string `$id`; otherwise the run SHALL fail naming the document.

#### Scenario: Selected from the catalog
- **WHEN** the catalog has a CatalogSchema `basic` and `resources.catalogSchemas.include.names` is `[basic]`
- **THEN** `catalogschema.basic.<fmt>` is written

#### Scenario: Not selected by default
- **WHEN** the catalog has CatalogSchema documents and the config has no `resources.catalogSchemas`
- **THEN** no CatalogSchema is resolved

#### Scenario: Missing id
- **WHEN** a CatalogSchema's `spec` has no `$id`, or `$id` is an empty string
- **THEN** the run fails naming the document and `$id`

### Requirement: CatalogSchema output
In `tf`, a CatalogSchema's whole `spec` SHALL be written as `schema = jsonencode(...)`; in `tf.json`, as a JSON string in `schema`. Its keys SHALL be kept exactly as given at every depth. `json` and `yaml` output SHALL be the `spec` itself.

#### Scenario: HCL
- **WHEN** a CatalogSchema with `metadata.path: basic` and `spec: {$id: "https://x/basic", type: object, properties: {maxTokens: {type: integer}}}` is written as `tf`
- **THEN** the resource has `bucket`, `path` and `schema = jsonencode({...})` containing `$id` and `maxTokens` unchanged

#### Scenario: Terraform JSON
- **WHEN** the same document is written as `tf.json`
- **THEN** `schema` is a string that parses as JSON equal to the `spec`

### Requirement: Model kind
`kind: Model` SHALL use the config section `models` and the Terraform resource `aidial_model`, with the placement rules of the `platform` kinds and no `name` attribute (the provider computes it). In Terraform output, a string `spec.type` SHALL be written as the provider's uppercase enum, and an unknown type SHALL be an error naming the model.

#### Scenario: Type enum
- **WHEN** a Model with `spec.type: chat` is written as `tf`
- **THEN** the resource has `type = "CHAT"`

#### Scenario: Unknown type
- **WHEN** a Model with `spec.type: vision` is written as `tf`
- **THEN** the run fails naming the model and the type

### Requirement: Role kind
`kind: Role` SHALL use the config section `roles` and the Terraform resource `aidial_role`, with the placement rules of the `platform` kinds and no `name` attribute (the provider computes it). References and `apply` SHALL know a role as its document name or as `roles/<bucket>/<path>`. In Terraform output, each `limits` entry SHALL be written as `jsonencode(...)` in `tf`, and as a JSON string in `tf.json`.

#### Scenario: Default role name
- **WHEN** the Role `user` with `metadata.path: user` is written as `tf` with default settings
- **THEN** the resource has no `name` attribute

### Requirement: Role content
A Role's `spec` SHALL contain only `limits`, `costLimit` and `share`. Values under `limits.<id>` and `costLimit` SHALL be non-negative integers or `"unlimited"`, and values under `share.<id>` SHALL be non-negative integers. `"unlimited"` values SHALL be omitted from the output. Keys of `limits` SHALL NOT be checked against other resolved documents.

#### Scenario: Unlimited dropped
- **WHEN** a Role has `limits.alpha.chat: {minute: 1000, day: unlimited}`
- **THEN** the output has `minute: 1000` and no `day` for `alpha.chat`

#### Scenario: Invalid value
- **WHEN** a Role has `costLimit.day: -1`
- **THEN** the run fails naming the role and the field

#### Scenario: Limit for a model not resolved
- **WHEN** a Role has limits for `gamma.chat` and no `gamma.chat` is resolved in this run
- **THEN** the role is written with that entry and no error or warning

### Requirement: Key kind
`kind: Key` SHALL use the config section `keys` and the Terraform resource `aidial_key`, with the placement rules of the `platform` kinds and no `name` attribute. The Terraform resource SHALL carry the converted `spec` fields (`key`, `project`, `role`, `roles`, `secured`).

#### Scenario: Standalone key as Terraform
- **WHEN** `resources/keys.yaml` defines a Key `ci` with `metadata: {path: ci}` and `spec: {key: "${var.ci_key}", project: ci, roles: [user]}` and the format is `tf`
- **THEN** `key.ci.tf` has `resource "aidial_key" "ci"` with `bucket = "platform"`, `path = "ci"`, `key = "${var.ci_key}"`, `project = "ci"`, `roles = ["user"]` and no `name`

#### Scenario: Key name setting rejected
- **WHEN** the config sets `resources.keys.terraform.name`
- **THEN** the run fails saying the `terraform` block was removed

#### Scenario: Secret from the environment
- **WHEN** a Key has `spec.key: "@{env.CI_KEY}"` and `CI_KEY` is set
- **THEN** the written output contains the variable's value, like any other environment reference

### Requirement: Route kind
`kind: Route` SHALL use the config section `routes` and the Terraform resource `aidial_route`, with the placement rules of the `platform` kinds and no `name` attribute (the provider computes it). Its `spec` fields SHALL convert by the same rules as model fields, with `upstreams[].extraData` contents kept unchanged.

#### Scenario: Route as Terraform
- **WHEN** a Route `health` has `metadata.path: health` and `spec: {paths: [/health], methods: [GET], response: {status: 200, body: ok}, rewritePath: false}` and the format is `tf`
- **THEN** `route.health.tf` has `resource "aidial_route" "health"` with no `name`, `paths`, `methods`, `response` and `rewrite_path = false`

#### Scenario: Route as JSON
- **WHEN** the same Route is written as `json`
- **THEN** `route.health.json` is the Route's `spec` unchanged

### Requirement: ApplicationTypeSchema content
An `ApplicationTypeSchema`'s `spec` SHALL be a JSON Schema with a non-blank string `$id`; otherwise the run SHALL fail naming the document. The `spec` SHALL be written as given, with no key conversion. The kind SHALL use the config section `applicationTypeSchemas` and the Terraform resource `aidial_application_type_schema`, with the placement rules of the `platform` kinds and no `name` attribute. In `tf` the whole `spec` SHALL be written as `schema = jsonencode(...)`, and in `tf.json` as a JSON string in `schema`.

#### Scenario: Missing id
- **WHEN** an ApplicationTypeSchema has no `$id`
- **THEN** the run fails naming the document and `$id`

#### Scenario: Terraform
- **WHEN** an ApplicationTypeSchema `quick` with `metadata.path: quick` is written as `tf`
- **THEN** `applicationtypeschema.quick.tf` has `resource "aidial_application_type_schema" "quick"` with `bucket = "platform"`, `path = "quick"`, `schema = jsonencode({...})` and no `name`

#### Scenario: Written as YAML
- **WHEN** an ApplicationTypeSchema `basic` is resolved as `yaml`
- **THEN** `applicationtypeschema.basic.yaml` contains the schema with every key unchanged

### Requirement: Application, ToolSet, Interceptor and Translator kinds
The resolver SHALL support `Application` (section `applications`, resource `aidial_application`), `ToolSet` (`toolsets`, `aidial_toolset`), `Interceptor` (`interceptors`, `aidial_interceptor`) and `Translator` (`translators`, `aidial_translator`). Each SHALL be written as `json`, `yaml`, `tf` and `tf.json`; json and yaml SHALL be the bare `spec`. Each SHALL require `metadata.path`, and a `name` in the `spec` SHALL NOT be written in Terraform output. Their documents SHALL otherwise be kept as given, with no defaults and no content checks.

#### Scenario: Application as HCL
- **WHEN** an Application `chat-app` with `metadata: {bucket: public, path: chat-app}` and `spec: {endpoint: "http://app/chat", displayName: Chat}` is written as `tf`
- **THEN** `application.chat-app.tf` has `resource "aidial_application" "chat_app"` with `bucket = "public"`, `path = "chat-app"`, `endpoint` and `display_name`

#### Scenario: Translator
- **WHEN** a Translator `t1` with `spec: {in: openaiChatCompletions, out: anthropicMessages, baseUrl: "http://t"}` is written as `tf.json`
- **THEN** the resource `aidial_translator` has `in`, `out` and `base_url`

#### Scenario: Plain formats unchanged
- **WHEN** the same Application is written as `json`
- **THEN** the file is the `spec` as authored

#### Scenario: Terraform settings rejected
- **WHEN** the config sets `resources.interceptors.terraform`
- **THEN** the run fails saying the `terraform` block was removed

### Requirement: Alias kind
`kind: Alias` SHALL use the config section `aliases`, the Terraform resource `aidial_alias` and Core's `aliases` collection. It SHALL NOT be selected unless the config says so. Its `spec` is kept as given and uses Core's shape: `presentAs` and `target: {path}`. In `tf` and `tf.json`, `presentAs` SHALL be written as `present_as` and `target.path` as `target_path`; a `target` holding any other key SHALL be an error naming the document. The provider computes `name`, so a `name` in the `spec` SHALL NOT be written.

#### Scenario: Alias as HCL
- **WHEN** an Alias `fast` with `metadata.path: fast` and `spec: {presentAs: model, target: {path: "models/gpt"}}` is written as `tf`
- **THEN** `alias.fast.tf` has `resource "aidial_alias" "fast"` with `bucket = "platform"`, `present_as = "model"` and `target_path = "models/gpt"`

#### Scenario: Not selected by default
- **WHEN** the catalog has Alias documents and the config has no `resources.aliases`
- **THEN** no Alias is resolved

#### Scenario: Unsupported target key
- **WHEN** an Alias has `target: {path: "models/gpt", version: "1"}` and is written as `tf`
- **THEN** the run fails naming the Alias and `spec.target.version`
