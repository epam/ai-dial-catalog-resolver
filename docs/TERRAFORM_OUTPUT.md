# Terraform output

`tf` and `tf.json` render the same attribute map through two emitters, so the
two formats never disagree. `bucket` and `path` are the document's
[`metadata`](RESOURCE_DOCUMENTS.md#placement-metadata). The resource type is fixed per kind
(`aidial_model`, `aidial_role`, `aidial_catalog_schema`, `aidial_key`,
`aidial_route`, `aidial_application_type_schema`), and `name` is never written:
the provider computes it, because DIAL Core derives it from the path. There are
no per-kind Terraform settings. The only Terraform
settings are the global `terraform.schema` and `terraform.linkReferences`.

## Links between resources

Some fields name another resource: `catalogSchemaId` (model, application,
toolset, interceptor), an application's `applicationTypeSchemaId`, the roles
named by `userRoles` (model, route, application, toolset, interceptor, router, alias)
and a key's `roles` / `role`, and an alias's `target.path`. In `tf`
and `tf.json` output, such a value becomes a link to the resource this run
generated for it, so Terraform creates the target first:

```hcl
resource "aidial_model" "beta_chat" {
  catalog_schema_id = aidial_catalog_schema.basic.schema_id
}

resource "aidial_key" "ci" {
  roles = [
    aidial_role.user.name,
  ]
}
```

`tf.json` writes the same expression as `"${aidial_role.user.name}"`. Authors
write nothing special; the spec keeps the plain value, and `json` / `yaml`
output is unchanged.

- A schema, catalog or application type, is matched by its `$id`, after
  `@{...}` expansion.
- An alias's `target.path` is `models/<name>`, `applications/<name>`,
  `toolsets/<name>` or `routers/<name>`; `<name>` matches a resolved deployment by its document name
  or its `metadata.path`. The provider takes `target_path` as a plain string, so
  the link is a template, `"models/${aidial_model.gpt.api_name}"` (the same
  string in `tf.json`).
- A package is matched by `@<path>`, the form a policy's `object` uses, and links
  to its `reference` attribute. A policy is matched by its document name or
  `metadata.path` (an assignment's `policy`), and an assignment by its path (a
  cap's `attached_to`); both link to `path`.
- A role is matched by its document name (`user`) or by the name Core derives
  from its place, `roles/<bucket>/<path>` (`roles/platform/user`).
- A value that matches nothing in this run stays a string, with no warning: the
  target may be managed elsewhere. In a list, each entry is matched on its own,
  so `userRoles: [user, external]` links the first and keeps the second.
- Role `limits` keys and `grantedKeys` are not linked.
- If links form a cycle the run fails and names the resources. No field can do
  this today.
- All files go to one `output.path`, so every link stays inside one Terraform
  module. Resources that must live in other modules need the setting below.

`terraform.linkReferences: false` turns this off and writes the plain strings
every earlier release wrote. A config that commits generated Terraform sees a
one-time diff when it upgrades; the resources themselves do not change.

```yaml
terraform:
  linkReferences: false             # default: true
```

## Provider schema

By default the renderer decides from key names alone which keys to rename and
which values are data to pass through (the rules below). Those rules can fall
behind the Terraform provider, so a config may point at the provider's own
schema and let that decide instead:

`terraform.schema` is a global Terraform setting, at the config root (the other
is `terraform.linkReferences`, above):

```yaml
terraform:
  schema: tf-schema.json            # relative to the project root, or absolute
  # schema: https://example.com/dial/tf-schema.json
```

The renderer targets the published
[`epam/aidial`](https://registry.terraform.io/providers/epam/aidial)
provider (source: `github.com/epam/terraform-provider-aidial`), whose
resources are `aidial_model`, `aidial_role`, `aidial_catalog_schema`,
`aidial_key` and `aidial_route`. Output written for the earlier
`dial_*` names is no longer produced. Export the schema from a workspace that
has the provider installed (`required_providers { aidial = { source =
"epam/aidial" } }`):

```bash
terraform providers schema -json > tf-schema.json
```

**Provider compatibility.** This release of the resolver is built and tested
against `epam/aidial` **0.3.10** (`terraform.PROVIDER_VERSION`); the schema
fixture is that release's export, and `tests/fixtures/provider-schema.meta.json`
records it. Pin your Terraform workspace to the same release
(`version = "= 0.3.10"` in `required_providers`) and export the schema from it.
Other releases may work: a key the schema does not describe still renders by
the built-in rules, with a warning. Moving the resolver to a new provider
release means re-exporting the fixture with
`tests/refresh_provider_schema.sh <version>`, bumping `PROVIDER_VERSION`, and
fixing whatever the tests show. Do both in the same commit as a resolver
release.

The test fixture `tests/fixtures/provider-schema.json` is such an export, and
`tests/refresh_provider_schema.sh <provider-version>` regenerates it (needs
`terraform`, `jq` and registry access; both are in the devcontainer). It
installs that exact provider version in a scratch workspace and writes the
export next to `provider-schema.meta.json`, which records the provider source,
the resolved version and the Terraform version. With no argument the script
reuses the recorded version. `OUT_DIR=build tests/refresh_provider_schema.sh
<version>` writes the pair elsewhere instead.

The value is a path (relative paths are under the project root, like every
other path in the config) or an `https://` URL; plain `http://` and other
schemes are refused. A URL is downloaded once per run, with no credentials. Only
`tf` and `tf.json` output reads it; `json` and `yaml` ignore the setting.

The schema is read once per run and layered under the built-in rules:

- **A key the schema describes** is written under the schema's attribute name
  (an exact match first, then the snake_case form). Its type then decides the
  value: `map` and `dynamic` attributes pass through unchanged at every depth,
  nested objects are converted against their own attributes, and a map of
  objects (`interfaces`) keeps its keys and converts each value.
- **A key the schema does not describe** is snake_cased and its contents follow
  the built-in rules, so a catalog that is ahead of the provider still renders.
  One warning per run lists those paths (`aidial_model.upstreams.newField`) on
  stderr.
- **A schema that is named but unusable fails the run** — unreadable, not JSON,
  not a provider schema export, or without the resource. There is no silent
  fallback to the built-in rules. Leave the setting out to use them.

Attributes come from `resource_schemas` for the resource type that is written:
the kind's resource type (`aidial_model`, `aidial_role`,
`aidial_catalog_schema`, `aidial_key`, `aidial_route`,
`aidial_application_type_schema`). A resource type defined by several providers in
the schema is an error.

What the renderer does to a resolved spec without a schema:

- **Field names become snake_case** — `displayName` → `display_name`,
  `limits.maxPromptTokens` → `max_prompt_tokens`.
- **Data keys' contents are left alone.** `features`, `defaults`,
  `defaultHeaders`, `extraData` and `secretExtraData` hold feature flags,
  header names, arbitrary request defaults and upstream extra data — not field
  names. Their contents pass through untouched, at every depth, though the key
  itself still becomes
  snake_case (`extraData` → `extra_data`). A blanket recursive rename of the
  contents would break them.
- **`interfaces` is one level opaque.** Its own keys are provider identifiers
  (e.g. `anthropicMessages`) and keep their camelCase — a blanket recursive
  rename would turn that into `anthropic_messages` and break it. But each
  provider's config is ordinary field names, so it is converted normally:
  `interfaces.anthropicMessages.baseUrl` becomes `base_url`.
- **`type` is uppercased** to the provider's `CHAT`/`COMPLETION`/`EMBEDDING`
  enum. An unrecognised type is a hard error rather than a silent pass-through.
- **`spec.name` is dropped** in favour of the kind's `name` setting; 52
  catalog models carry one, and emitting both would duplicate the attribute.
- **Strings stay strings.** Prices like `"0.0000002"` are never round-tripped
  through a float.
- **Interpolation passes through.** `${...}` and `%{...}` in a string value are
  written unchanged for Terraform to evaluate; `$${` and `%%{` are the literal
  forms. `tf` and `tf.json` behave the same.

The resource label comes from the document name with non-identifier characters
replaced (`openai.gpt-5.6-luna-2026-07-09` → `openai_gpt_5_6_luna_2026_07_09`).
It is deliberately not configurable: the name is unique per kind and
environment, whereas `spec.overrideName` is shared between an
`openai.*` model and its `dial.*` twin and would collide in an environment
carrying both.

HCL output is emitted **already `terraform fmt` canonical** — `=` aligned
across runs of consecutive single-line attributes, no padding on multi-line
ones — so a `terraform fmt` in CI produces no diff against committed output.
A test asserts this with the real binary when one is installed.

Roles render in the same format as models: under `-f tf` and `-f tf.json`, each
`role.<name>` file is an `aidial_role` resource. Catalog schemas, keys and routes
render as `aidial_catalog_schema`, `aidial_key` and `aidial_route`. Each `limits.<model>` entry and each `share.<application>` entry is
written with `jsonencode()` in HCL and as a JSON string in `.tf.json`, and
`"unlimited"` values are dropped as the implicit default.

## Prices in Terraform output

Write prices as strings (`prompt: "0.1"`). `json` and `yaml` keep them. Provider
0.3.0 takes every price as a rate object, so `tf` and `tf.json` write
`prompt = { rate = "0.1" }`, and likewise for `completion`, `cacheRead` and
`cacheWrite`. A conditional price (`test`, `ifTrue`, `ifFalse`) is written as
authored, with the same names in snake_case.

## Upstream authentication (`authType`)

Core 0.50 writes an upstream's `authType` as an object, `{type, headerName}`,
where `type` is `API_KEY`, `BEARER` or `CUSTOM_HEADER` (`headerName` is required
for `CUSTOM_HEADER`, not allowed otherwise). The schemas accept that object and
also the earlier plain string (`authType: BEARER`). `json` and `yaml` output keep
what you wrote. `tf` and `tf.json` write the provider's two attributes:
`auth_type` and `auth_header_name`; a string is written as `auth_type` as is.
`CUSTOM_HEADER` needs Core 0.50 or newer and provider 0.3.0 or newer. Core 0.50.1 still
accepts the string form, but only the object form is documented, so prefer it.

A model's `provider` (Core 0.50.2) is written as `provider_name` in `tf` and
`tf.json` (provider 0.3.3); `json` and `yaml` keep `provider`.

Core 0.51.0 and provider 0.3.10 add, on existing kinds: `analyticsSecured`
(Model, Interceptor, ToolSet, Application, Alias; written as `analytics_secured`),
an Application's `resourceDependencies`, a Key's `budget` (`costObject`,
`policy`; the policy must already exist in Core) and an Alias that targets
`routers/<name>` with `presentAs: router`. A model `type` of `moderation` or
`transcription` is written as `MODERATION` or `TRANSCRIPTION`. These attributes
need Core 0.51.0 or newer; against an older Core the apply fails with Core's own
"unrecognized field" error, and documents that do not use them are unchanged.
