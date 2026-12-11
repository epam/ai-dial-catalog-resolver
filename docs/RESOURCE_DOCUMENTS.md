# Resource documents

Every document, in the catalog or in `resources/`, is a YAML mapping with this
envelope and nothing else at the top level:

```yaml
apiVersion: catalog.dialx.ai/v1alpha1
kind: Model            # one of the kinds in the table below
name: alpha.chat
labels: {adapter: direct}   # optional
metadata: {path: alpha}     # where the resource lives in Core, see below
spec: {type: chat}          # optional
```

Documents are identified by `(kind, name)`; two catalog documents with the same
pair, or two in one resource directory, are an error. Documents of different
kinds may share a name. A missing `name`, an unknown `kind`, an unknown top-level field or a
`Group` in a resource directory fails with a message naming the file.

`apiVersion: catalog.dialx.ai/v1alpha1` is the only accepted value, on every
kind and in group files. The earlier `models.dialx.ai/v1alpha1` is an error.

## Placement: `metadata`

`metadata.bucket` and `metadata.path` say where a resource lives in Core: they
become the `bucket` and `path` of its Terraform resource and the
`/v1/<collection>/<bucket>/<path>` URL `--apply` pushes to. They are not part of
the resource body, so `json` and `yaml` output stay the bare `spec`.

| Kinds | `metadata.bucket` | `metadata.path` |
| --- | --- | --- |
| `Model`, `Role`, `CatalogSchema`, `Key`, `Route`, `ApplicationTypeSchema`, `Interceptor`, `Translator`, `Router`, `Package`, `Policy`, `PolicyAssignment`, `GlobalSettings` | optional, default `platform`, and `platform` is the only value Core allows | required; one Core name with no `/`, except `Policy` (`<name>` or `<costObject>/<name>`), `PolicyAssignment` (exactly `<costObject>/<id>`) and `GlobalSettings` (always `global`, so it may be left out) |
| `Alias` | optional, default `platform`; `public` is the only other value | required |
| `Application`, `ToolSet` | required, any non-empty string | required |

`path` has no default: catalog documents do not carry one, so supply it from any
layer. The usual way is one group fragment for the whole kind, which every
document it matches picks up:

```yaml
# groups/placement.yaml
apiVersion: catalog.dialx.ai/v1alpha1
kind: Group
name: placement
metadata:
  path: "@{name}"          # or "models.@{name}", "@{spec.overrideName}", ...
```

```yaml
# config.yaml
resources:
  models:
    groups:
      - name: placement
```

For models, roles and routes the provider's `name` is derived by DIAL Core from
the path, so the path is also the resource's name. `"@{name}"` keeps it equal to
the document name; avoid `@{spec.overrideName}` (an `openai.*` model and its
`dial.*` twin share one, so they would collide) and a folder in the path unless
you want it in the name.

`metadata` merges like `spec` (a `null` deletes a key), may use `@{...}`
[references](../README.md#references), and is checked after merging and expanding. These
are errors whatever `validate` says, and nothing is written or pushed:

- a missing `path`, or a missing `bucket` where one is required;
- a `bucket` other than `platform` on a kind that allows only that;
- a `path` that is not one Core name: it may contain only letters, digits and
  `. _ % : @ [ ] ( ) -`. A `/`, a space or any other character is refused, so
  `openai/gpt-5` is an error (Core answers 400 to a `/` in a path in every
  collection). Blank, empty-segment, `.`/`..` and control-character paths fail
  the same check;
- two documents of one kind with the same `bucket` and `path`. The error names
  both. A group path such as `models` for every model causes this.

Selectors (`include`, `exclude`, group `select`) can match `.metadata.<field>`
like any other field, with the usual limits: they see the value before `@{...}`
expansion, and `include`/`exclude` run on catalog documents before any group, so
they only see `metadata` the catalog document itself carries.

## Kinds

| Kind | Config section | Terraform | Selected by default |
| --- | --- | --- | --- |
| `Model` | `models` | `aidial_model` | yes |
| `Role` | `roles` | `aidial_role` | no: needs `include` |
| `CatalogSchema` | `catalogSchemas` | `aidial_catalog_schema` | no: needs `include` |
| `Key` | `keys` | `aidial_key` | no: needs `include` |
| `Route` | `routes` | `aidial_route` | no: needs `include` |
| `Application` | `applications` | `aidial_application` | no: needs `include` |
| `ToolSet` | `toolsets` | `aidial_toolset` | no: needs `include` |
| `Interceptor` | `interceptors` | `aidial_interceptor` | no: needs `include` |
| `Translator` | `translators` | `aidial_translator` | no: needs `include` |
| `ApplicationTypeSchema` | `applicationTypeSchemas` | `aidial_application_type_schema` | no: needs `include` |
| `Router` | `routers` | `aidial_router` | no: needs `include` |
| `Package` | `packages` | `aidial_package` | no: needs `include` |
| `Policy` | `policies` | `aidial_policy` | no: needs `include` |
| `PolicyAssignment` | `policyAssignments` | `aidial_policy_assignment` | no: needs `include` |
| `GlobalSettings` | `globalSettings` | `aidial_global_settings` | no: needs `include` |
| `Alias` | `aliases` | `aidial_alias` | no: needs `include` |

Provider 0.3.0 has a resource for every kind, so all of them can be written as
`tf` and `tf.json`. Their documents are kept as given (no defaults), and all
but the two schema kinds have an authoring schema (see
[Schemas and validation](SCHEMAS.md#schemas-and-validation)),
and the provider computes `name`. A `Router` (Core 0.51.0) is a deployment with
`interfaces` (never an `endpoint`) and a `mode` of `proxy` or `decision`; a
`decision` block needs `mode: decision`. A `Package` lists `deployments` (at least
one, in order) and an optional `description`; a policy names it as `@<path>`,
which Terraform output links to its `reference`. A `Policy` (Core 0.51.0)
is a spending budget or cap; its `object` may list a package as `@<path>`, and its
`id` and cost object come from its path. A `PolicyAssignment` names a policy by
path in `policy`; json, yaml and `apply` carry its `costObject`, which is the
folder of its path unless the spec sets one, and Terraform leaves it to the
provider. A `GlobalSettings` document is the settings of one bucket; there is one
per bucket, its path is `global`, and Terraform output has no `path` for it. Quote
the policy subject functions (`function: "TRUE"`), since YAML reads a bare `TRUE`
as a boolean. All five new kinds are preview APIs in Core
and the provider. A `Translator`'s `spec` is
`in`, `out` and `baseUrl`; an `Alias`'s is Core's own shape, `presentAs` and
`target: {path: models/<name>}` (`applications/<name>`, `toolsets/<name>`,
`routers/<name>`),
which Terraform output writes as `present_as` and `target_path`. A `target` with
any other key (Core's `id`, `version`) cannot be written and fails the run. An
`ApplicationTypeSchema`'s
`spec` is the JSON Schema itself and must have a non-blank string `$id`, which
Core keys it by (Core's admin manifests call this kind `Schema`). In Terraform
it is written like a catalog schema, as `schema = jsonencode(...)` with its keys
unconverted, and its resource has no `name` attribute. References between these
kinds and other documents are not checked, except that Terraform output links
them when this run resolved the target (see below).

A role's `spec` may hold only `limits`, `costLimit` and `share`. Values are
non-negative integers (`limits` and `costLimit` also accept `"unlimited"`, which
is dropped from the output). Role `limits` keys are not checked against the
resolved models.

A catalog schema's `spec` is the JSON Schema itself and must have a non-blank
string `$id`. Models point to it through `catalogSchemaId`; in Terraform output
that value becomes a [link to the schema](TERRAFORM_OUTPUT.md#links-between-resources). A literal `@{` in a schema (a `pattern` or `default`) is a reference
like anywhere else; write `@@{` to keep it. Its Terraform resource has no
`name` attribute. Its placement follows [Placement](#placement-metadata).

```yaml
# catalog/catalogSchemas/basic.yaml
apiVersion: catalog.dialx.ai/v1alpha1
kind: CatalogSchema
name: basic
spec:
  $id: https://schemas.example.com/basic
  type: object
  properties:
    maxTokens: {type: integer}
```

With `resources.catalogSchemas.include.names: [basic]`, `catalogschema.basic.json`
is the schema above and `catalogschema.basic.tf` is:

```hcl
resource "aidial_catalog_schema" "basic" {
  bucket = "platform"
  path   = "basic"
  schema = jsonencode({
    "$id" = "https://schemas.example.com/basic"
    type  = "object"
    properties = {
      maxTokens = {
        type = "integer"
      }
    }
  })
}
```

The schema is written whole: `$id` and property names such as `maxTokens` are
never renamed or snake-cased, and in `tf.json` `schema` is a JSON string.

A key's `spec` holds `key`, `project`, `role`, `roles` and `secured`; a route's
holds `paths`, `methods`, `rewritePath`, `upstreams`, `response`, `userRoles`,
`order`, `maxRetryAttempts`, `attachmentPaths` and `permissions`. Both are
normally standalone documents in `resources/`. Fields convert like model
fields (`rewritePath` becomes `rewrite_path`), with `upstreams[].extraData`
kept as written. Role references (`roles`, `userRoles`) are not checked.

```yaml
# resources/ci-key.yaml
apiVersion: catalog.dialx.ai/v1alpha1
kind: Key
name: ci
spec:
  key: ${var.ci_key}
  project: ci
  roles: [user]
```

```yaml
# resources/health-route.yaml
apiVersion: catalog.dialx.ai/v1alpha1
kind: Route
name: health
spec:
  paths: [/health]
  methods: [GET]
  response: {status: 200, body: ok}
  rewritePath: false
```

`key.ci.tf` is a `resource "aidial_key" "ci"` with `key = "${var.ci_key}"`, and
`route.health.tf` a `resource "aidial_route" "health"` with `rewrite_path = false`.

**Key secrets.** Write `key: ${var.ci_key}`: it passes through to Terraform and
the secret stays in a Terraform variable. `key: "@{env.CI_KEY}"` writes the
variable's value into the resolved files, so do not commit that output. A
literal key is written as is and is not rejected. `terraform fmt` rewrites a
string that is only `"${var.x}"` to `var.x`; the renderer keeps it as written.

## Selecting catalog documents

Selection, groups and Terraform settings are set per kind, under
`resources.<section>` in the config:

```yaml
resources:
  models:
    include:
      select: '.labels.tier == "prod-*"'   # `names` and `select` are OR'd
      names: [dial.alpha.chat]
    exclude:
      select: '.name == "*-reasoning"'
    groups:
      - name: eu-region
        select: '.labels.region == "eu"'
  roles:
    include:
      select: '.name == "*"'              # every catalog role
```

- Models are all selected when `include` is absent. Other kinds are never
  selected without an `include` that has `names` or `select` (`select: '.name
  == "*"'` takes all); an empty `include` is an error.
- An `include` that matches no catalog document is an error naming the section.
- Selection applies to the catalog only. A document in `resources/` that has no
  catalog match is always resolved.
- A selector is `.<path> == "<value>"` or `!=` clauses joined by `&&` and `||`
  (`&&` binds tighter, no parentheses); `*` matches any run of characters.

## Layering

A document is built from layers, in this order: the base (the catalog document,
or, for a standalone document, its first layer), the groups of its kind, then
the later consumer layers, then `@{...}` [references](../README.md#references).

- A document in `resources/` whose `(kind, name)` matches a selected catalog
  document is an **override**, merged last. One that matches a catalog document
  that is not selected is an error. Otherwise it is **standalone** (a private
  model, a role) and is always resolved.
- `resourcesPath` is a directory or a list of them (default `resources/`).
  With several, each later directory is merged over the earlier ones, so a
  shared `resources/common/` can sit under `resources/dev/`.
- `resources.<section>.groups` is an ordered list of rules; each applies
  `groupsPath/<name>.yaml` (default `groups/`) to documents of that kind whose
  current merged state matches the rule's `names`/`select`. A rule with neither
  matches every document of the kind. A group file is `kind: Group` with
  `name` equal to the rule's name; only its `labels`, `metadata` and `spec` are
  merged.
- Merging is recursive for maps, replacing for arrays, and a `null` on the
  right deletes the key.
