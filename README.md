# ai-dial-catalog-resolver

Resolves DIAL resource configuration for consumer repositories: takes a catalog
of base resource definitions (models, roles, catalog schemas, keys, routes and
the other DIAL Core kinds), applies a consumer's selection rules, group
fragments and overrides, and writes one resolved file per resource as JSON,
YAML or Terraform.

This is a standalone, versioned dependency. It holds no configuration of its
own — every path it touches is derived from the config file a consumer hands
it.

```
models-catalog/            base model definitions + JSON Schemas   (shared)
consumer-repo/             one team's config, resources, groups    (per team)
ai-dial-catalog-resolver/   this repo — the resolver                (shared)
```

How the resolver is built and why: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Usage

Run it from the consumer repository, which supplies the config:

```bash
cd consumer-repo
../ai-dial-catalog-resolver/resolve.py
../ai-dial-catalog-resolver/resolve.py --config prod.yaml --format yaml
```

A config describes one environment. To resolve several, keep one config file per
environment (`dev.yaml`, `prod.yaml`) and run the resolver once for each.

| Flag | |
| --- | --- |
| `-c, --config PATH` | config file, relative to the current directory (default `config.yaml`) |
| `-f, --format` | `json`, `yaml`, `tf`, or `tf.json`; overrides `output.format` in the config (default `json`) |
| `--validate` | check every resolved document and group file against its [schema](#schemas-and-validation), report violations as errors and exit without writing output |
| `--apply` | after writing the files, [push the resolved documents to a DIAL Core](#applying-to-a-dial-core-testing-only) (testing only); same as `apply.enabled: true` |
| `--dry-run` | with apply on, print the ordered plan and send nothing |
| `--print-schema KIND` | print the JSON Schema of `model`, `role`, `key`, `route`, `application`, `toolset`, `interceptor`, `translator`, `alias` or `group` and exit; needs no config |
| `--version` | print the resolver version |

Paths inside the config resolve relative to the project root, the directory that
holds the config file (`consumer-repo/` for `consumer-repo/dev.yaml`), whatever
the current directory is, so the resolver can live anywhere.

### Consumer layout

A consumer repo has three flat directories beside its config file. There are no
per-kind subdirectories, and file names do not matter:

```
consumer-repo/
  dev.yaml           the config: one environment
  resources/         your documents: overrides of catalog resources, and your own
  groups/            group fragments
  resolved/          output, one file per resource (generated)
```

A document's type comes only from its `kind:` field, in the catalog and in
`resources/` alike, so `resources/` can hold a model override, a role and a
private model side by side, in any subdirectories. Every YAML file in it (hidden
files and directories excepted) must be a resource document; see
[Resource documents](#resource-documents).

### Running with Docker

The intended way to run the resolver on a local machine is the Docker image:
nothing to install, and the host only supplies the consumer repo and a place for
the output. The *project root* (see above) is what gets mounted: it holds the
config file, `resources/`, `groups/` and the rest of the consumer layout.

Published images (multi-arch, `linux/amd64` and `linux/arm64`) are available from
both registries; the `development` tag follows the `development` branch:

```bash
docker pull ghcr.io/epam/ai-dial-catalog-resolver:development
docker pull docker.io/epam/ai-dial-catalog-resolver:development
```

To build it yourself instead:

```bash
docker build -t ai-dial-catalog-resolver .

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/consumer-repo:/data/consumer-repo:ro" \
  -v "$PWD/out:/output" \
  -e OUTPUT_DIR=/output \
  -w /data/consumer-repo \
  ai-dial-catalog-resolver --config dev.yaml
```

- **Consumer directory.** Mount the consumer repo (the project root, which
  holds the config file, `resources/` and `groups/`) to `/data/consumer-repo` and make it
  the working directory. Paths in the config resolve against it, as they do
  anywhere else; `:ro` is enough because nothing is written there as long as
  `output.path` points elsewhere. `--config` is relative to the working
  directory (`-w`), not to the mount.
- **Output directory.** The resolver writes to the config's `output.path`, so
  point that at the mounted directory. The portable form reads it from the
  environment, so the same config also works when run directly (set
  `OUTPUT_DIR` to any local path):

  ```yaml
  output:
    path: "@{env.OUTPUT_DIR}"
  ```

  A fixed absolute path (`path: /output/dev/`) works too and needs no `-e`.
  Output written anywhere that is not a mounted directory stays inside the
  container and is lost when it exits. Give each environment's config its own
  output directory.
- **File ownership.** The image runs as root by default, so without `--user`
  the generated files on a Linux host are owned by root.
- **Arguments.** Everything after the image name is a resolver flag (`--config`,
  `--format`, `--version`; see above).

**Passing secrets.** The container sees only the variables you pass. Anything
the config, groups or resources reference as `@{env.NAME}` (for example
`key: "@{env.OPENAI_API_KEY}"` in a group fragment) has to be forwarded, and so
does `CATALOG_TOKEN`. Write the name without a value and Docker takes it from
your shell, so the secret never appears in the command line or shell history:

```bash
export OPENAI_API_KEY=sk-xxxxxxxx
export CATALOG_TOKEN=ghp_xxxxxxxx

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/consumer-repo:/data/consumer-repo:ro" \
  -v "$PWD/out:/output" \
  -e OUTPUT_DIR=/output \
  -e OPENAI_API_KEY \
  -e CATALOG_TOKEN \
  -w /data/consumer-repo \
  ai-dial-catalog-resolver --config dev.yaml
```

For several variables, keep them in a file outside the repo and use
`--env-file ~/.config/dial/secrets.env` (`NAME=value` lines) instead of one
`-e` each. A variable that is referenced but not passed stops the run with an
error that names it. The value is written into the resolved files wherever it
is referenced, so do not commit that output; for values that should stay out of
files, leave a Terraform reference such as `"${var.openai_key}"` in the source,
which passes through untouched (see [References](#references)).

**Local catalog.** To use a catalog from the host instead of fetching one,
mount it and point `catalog.location` at the mounted path, here a sibling of the
consumer repo (`location: ../models-catalog`, relative to the project root):

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/consumer-repo:/data/consumer-repo:ro" \
  -v "$PWD/models-catalog:/data/models-catalog:ro" \
  -v "$PWD/out:/output" \
  -e OUTPUT_DIR=/output \
  -w /data/consumer-repo \
  ai-dial-catalog-resolver --config dev.yaml
```

No network access happens for a local catalog, so `CATALOG_TOKEN` is not
needed.

## Catalog

The config's `catalog` section says where the catalog lives. Every field
is optional; these are the defaults:

```yaml
catalog:
  location: https://github.com/epam/ai-dial-resource-catalog.git
  ref: development                    # git only: branch, tag or full commit SHA
  path: ""                            # directory to scan, relative to the catalog root
  # source: git | archive | local     # inferred from location when unset
  tokenEnv: CATALOG_TOKEN             # name of the env var holding the token
```

`location` is one of:

| Location | Source | Notes |
| --- | --- | --- |
| `../models-catalog` | `local` | a directory, relative to the config file's parent; used as-is, never fetched |
| `https://host/group/repo.git` | `git` | fetched at `ref` into a temporary directory |
| `https://host/catalog.tar.gz` | `archive` | `.zip`, `.tar.gz` or `.tgz`; extracted to a temporary directory |

Only HTTPS is supported. SSH URLs (`git@host:path`, `ssh://`) and plain `http://`
are rejected with an error, so a token is never sent in clear text. A local
location must be a directory; a local archive file is rejected.

Git is spoken by a pure-Python library (`dulwich`), so no `git` executable is
needed on the machine or in the Docker image. A fetched catalog is removed when
the run ends; nothing is cached between runs.

**Authentication.** If the variable named by `tokenEnv` (default
`CATALOG_TOKEN`) is set, it is sent with git requests as HTTP Basic credentials
(`x-access-token:<token>`, accepted by GitHub) and with archive
downloads as `Authorization: Bearer <token>`. An archive redirect to another
host never receives it. With the default variable unset, requests are
anonymous; a `tokenEnv` you set explicitly must be set, or the run fails. Keep
the token out of the config and the repo. Error messages never print it.

In GitLab CI, set `tokenEnv: CI_JOB_TOKEN` (or `CATALOG_TOKEN: $CI_JOB_TOKEN`). When the
token's value equals `CI_JOB_TOKEN`, git requests use the username `gitlab-ci-token`, which
GitLab requires for job tokens; any other token uses `x-access-token`. `CI_JOB_TOKEN` is
never sent unless a token variable carries it, and the catalog project must allow your
project in its job token allowlist. Archive downloads do not support job tokens.

In GitHub Actions, a catalog repository the workflow can read can use the job's own token: set
`CATALOG_TOKEN: ${{ secrets.GITHUB_TOKEN }}` (or a personal access token for another repository).

```bash
export CATALOG_TOKEN=ghp_xxxxxxxx
../ai-dial-catalog-resolver/resolve.py
```

**Environment references.** `location`, `ref` and `path` may use
`@{env.NAME}` (same syntax and escaping as [References](#references)); an unset
variable fails before anything is fetched. Field references (`@{spec.x}`) are
an error here.

```yaml
catalog:
  location: https://@{env.CATALOG_HOST}/epam/ai-dial-resource-catalog.git
  ref: "@{env.CATALOG_REF}"
```

`path` is relative to the catalog root: the repo root, or the extracted archive,
after a single top-level directory (as GitHub adds) is stripped. It
defaults to the root itself. Everything under it is scanned recursively, so the
catalog may keep models, roles and others in any folders; the folder never
decides a document's kind. Hidden files and directories (`.hidden-ci.yml`,
`.github/`) are skipped, and every other `*.yaml`/`*.yml` file must be a valid
resource document, or the run fails naming the file. Narrow `path` (for example
`path: models/`) when the catalog holds other YAML.

The catalog may not set `schema`; `catalog.schema` was never read and is
rejected.

## Resource documents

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

### Placement: `metadata`

`metadata.bucket` and `metadata.path` say where a resource lives in Core: they
become the `bucket` and `path` of its Terraform resource and the
`/v1/<collection>/<bucket>/<path>` URL `--apply` pushes to. They are not part of
the resource body, so `json` and `yaml` output stay the bare `spec`.

| Kinds | `metadata.bucket` | `metadata.path` |
| --- | --- | --- |
| `Model`, `Role`, `CatalogSchema`, `Key`, `Route`, `ApplicationTypeSchema`, `Interceptor`, `Translator` | optional, default `platform`, and `platform` is the only value Core allows | required |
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
[references](#references), and is checked after merging and expanding. These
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

### Kinds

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
| `Alias` | `aliases` | `aidial_alias` | no: needs `include` |

Provider 0.3.0 has a resource for every kind, so all of them can be written as
`tf` and `tf.json`. Their documents are kept as given (no defaults), and all
but the two schema kinds have an authoring schema (see
[Schemas and validation](#schemas-and-validation)),
and the provider computes `name`. A `Translator`'s `spec` is
`in`, `out` and `baseUrl`; an `Alias`'s is Core's own shape, `presentAs` and
`target: {path: models/<name>}` (`applications/<name>`, `toolsets/<name>`),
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
that value becomes a [link](#links-between-resources) to the schema. A literal `@{` in a schema (a `pattern` or `default`) is a reference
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

### Selecting catalog documents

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

### Layering

A document is built from layers, in this order: the base (the catalog document,
or, for a standalone document, its first layer), the groups of its kind, then
the later consumer layers, then `@{...}` [references](#references).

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

## Schemas and validation

The resolver ships JSON Schemas (draft 2020-12) for the authoring documents of
`Model`, `Role`, `Key`, `Route`, `Application`, `ToolSet`, `Interceptor`,
`Translator` and `Alias`, and for the `Group` envelope. Print one with
`resolve.py --print-schema model`, for example to point an editor at it
(`# yaml-language-server: $schema=...`).

Each run checks every selected resource after its layers (catalog, groups,
overrides) are merged and before `@{...}` references are expanded, and every
group file it reads. A schema violation is reported as
`Model 'alpha.chat': spec.maxRetryAttempts: 'three' is not of type 'integer'`.
The top-level `validate` setting decides what a violation costs:

| `validate` | |
| --- | --- |
| `warn` (default) | each violation is written to stderr and the run goes on |
| `error` | the run fails, reporting every violation, before any output is written |
| `off` | no check |

`--validate` runs the same check and exits without writing or pruning output,
treating violations as errors whatever `validate` says (it is an error together
with `validate: off`). Run it on a config that points at a catalog to check the
catalog alone.

What the schemas check, and what they do not:

- The envelope: `apiVersion` (only `catalog.dialx.ai/v1alpha1`), `kind`, `name`,
  `labels` (strings to strings), `metadata` (required, with `path`; `bucket` as
  the kind allows: `platform` only, `platform` or `public` for an Alias, any
  for an Application or ToolSet, which also require it) and no other top-level
  field. A Group's `metadata` is open
  and requires nothing.
- A `spec` shaped like the matching DIAL Core definition, plus a few
  properties the resolver requires: `type` for a Model (the Terraform provider
  needs it), `key`, `project` and `role` or `roles` for a Key, `endpoint` for an
  Interceptor, `baseUrl`, `in` and `out` for a Translator, and `presentAs` and
  `target` (with a `path`) for an Alias. An Application and a ToolSet require
  nothing in `spec`.
- `features`, `defaults`, `defaultHeaders` and `extraData` (and
  `secretExtraData`) are open mappings at any depth.
- Wherever a scalar is expected an `@{...}` reference is accepted too, and any
  property may be `null` (a pending delete).
- Unknown properties are **not** rejected, so a misspelled property passes. A
  Group's `spec` is not checked at all; the merged resource is.
- CatalogSchema and ApplicationTypeSchema have no schema: their `spec` is a JSON
  Schema itself, and only its `$id` is checked.
- An Application is also checked against Core's rule on where it runs: with an
  `application_type_schema_id` (or `applicationTypeSchemaId`) it has no
  `endpoint`, `mcp` or `function`; without one it has at least one of those or
  `interfaces`. A breach is reported like a schema violation, so `validate`
  decides what it costs.

### Regenerating the schemas

**The schemas are valid only if both output paths accept them.** The same
authored document is written as bare Core JSON/YAML (checked against Core's API,
the pinned Core version) and as Terraform (checked against the `epam/aidial`
provider schema, `terraform.PROVIDER_VERSION`). A property the schema allows but
only one side supports breaks the other output, so when you regenerate the
schemas or bump either version, confirm that Core and the provider both handle
every property the schemas permit, remembering that Terraform names parameters in
snake_case (`baseUrl` is `base_url`) while Core and the schemas use camelCase (the Core integration tests and the provider
fixture tests cover the two sides).

The schemas in `schemas/` are generated from one pinned DIAL Core release
(`schemas/meta.json`, which equals the Core version in `dial-core/`) and
`overlay/overlay.json`, which corrects Core's OpenAPI where it does not match
authoring documents (for example prices are strings and `unlimited` is a valid
limit) and lists each kind's required properties with the reason. A kind's overlay
`properties` add ones the OpenAPI lacks (Application's camelCase `externalServices`
and `allowUserExternalServices`; the OpenAPI has only the snake_case spellings,
which Core also accepts). To move to a
new Core release:

```bash
.venv/bin/python tools/gen_schemas.py --core-version 0.50.9
```

The command fetches that release's `docs/open_api_core.yaml` (cached in
`tests/.cache/`), rewrites `schemas/*.json` and `schemas/meta.json`, and lists the
properties added, removed and changed; review that list. Update the Core image
tag in `dial-core/docker-compose.yml` to match (a test enforces it), then run the
tests, including the Core integration tests, which check the required
properties against the running Core. A test regenerates the schemas and fails if
the committed files differ.

### Prices in Terraform output

Write prices as strings (`prompt: "0.1"`). `json` and `yaml` keep them. Provider
0.3.0 takes every price as a rate object, so `tf` and `tf.json` write
`prompt = { rate = "0.1" }`, and likewise for `completion`, `cacheRead` and
`cacheWrite`. A conditional price (`test`, `ifTrue`, `ifFalse`) is written as
authored, with the same names in snake_case.

### Upstream authentication (`authType`)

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

## Output formats

One file per resolved document, flat in `<output.path>/` (default `resolved/`),
named `<kind>.<name>.<format>`: `model.alpha.chat.tf`, `role.user.json`. The
format is `-f`, else `output.format`, else `json`:

| Format | File | |
| --- | --- | --- |
| `json` | `<kind>.<name>.json` | the resolved `spec`, as-is, for every kind (no `metadata`). The default |
| `yaml` | `<kind>.<name>.yaml` | the same document as block YAML |
| `tf` | `<kind>.<name>.tf` | a Terraform resource in HCL |
| `tf.json` | `<kind>.<name>.tf.json` | the same resource in Terraform's JSON syntax |

### Pruning stale output (`output.prune`)

By default the resolver deletes nothing: a file for a resource that is no longer
generated (a removed model, a changed filter, a switch from `tf.json` to `tf`)
stays in `output.path`. Set `output.prune: true` to have it removed:

```yaml
output:
  path: resolved/
  prune: true
```

With `prune: true` each run writes `.resolver-manifest.json` in `output.path`, a
sorted list of the files it wrote (no timestamp, so equal output gives an equal
file and it is safe to commit). The next run deletes only the files the previous
manifest lists and it did not write. Nothing else is ever deleted: not
`README.md` or `providers.tf`, not a file that merely looks like resolver output,
not subdirectories, and not symlinks. The first run after enabling the setting has
no manifest, so it deletes nothing; remove older stale files (including 0.1
`<model>.json` and `roles/`) once by hand. A manifest that is not valid, or that
lists anything but a bare file name, stops the run before any file is touched:
fix or delete it. Give each config its own `output.path`: configs that share a
directory would share one manifest. With `prune: false` no manifest is written and
an existing one is left as it is.

### Terraform output

`tf` and `tf.json` render the same attribute map through two emitters, so the
two formats never disagree. `bucket` and `path` are the document's
[`metadata`](#placement-metadata). The resource type is fixed per kind
(`aidial_model`, `aidial_role`, `aidial_catalog_schema`, `aidial_key`,
`aidial_route`, `aidial_application_type_schema`), and `name` is never written:
the provider computes it, because DIAL Core derives it from the path. There are
no per-kind Terraform settings, and `resources.<section>.terraform` is an error
(see [Migrating to 0.2](#migrating-to-02)). The only Terraform
settings are the global `terraform.schema` and `terraform.linkReferences`.

#### Links between resources

Some fields name another resource: `catalogSchemaId` (model, application,
toolset, interceptor), an application's `applicationTypeSchemaId`, the roles
named by `userRoles` (model, route, application, toolset, interceptor, alias)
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
- An alias's `target.path` is `models/<name>`, `applications/<name>` or
  `toolsets/<name>`; `<name>` matches a resolved deployment by its document name
  or its `metadata.path`. The provider takes `target_path` as a plain string, so
  the link is a template, `"models/${aidial_model.gpt.api_name}"` (the same
  string in `tf.json`).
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

#### Provider schema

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
against `epam/aidial` **0.3.7** (`terraform.PROVIDER_VERSION`); the schema
fixture is that release's export, and `tests/fixtures/provider-schema.meta.json`
records it. Pin your Terraform workspace to the same release
(`version = "= 0.3.7"` in `required_providers`) and export the schema from it.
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

## Applying to a DIAL Core (testing only)

For small, throwaway test environments the resolver can also send what it
resolved to a running DIAL Core, with no Terraform and no provider. It is off by
default and not meant for production.

```yaml
apply:
  enabled: true                 # or pass --apply; default false
  url: http://host.docker.internal:8081   # the dial-core/ Core, from the devcontainer
  apiKey: "@{env.CORE_API_KEY}" # an environment reference only, never the key
  # bearerToken: "@{env.CORE_TOKEN}"  # instead of apiKey: an opaque token, sent
  #                                   # as `Authorization: Bearer` (e.g. a CI id_token)
  timeout: 30                   # seconds per request (default 30)
  insecure: false               # true skips TLS verification (https only)
```

```bash
export CORE_API_KEY=...
resolve.py --config dev.yaml --apply --dry-run   # print the plan, send nothing
resolve.py --config dev.yaml --apply
```

- **Authentication.** Set exactly one of `apiKey` (sent as `Api-Key`) and
  `bearerToken` (sent as `Authorization: Bearer <token>`, no `Api-Key`). Both are
  `@{env.NAME}` references, never the value; an unset or empty variable is an
  error. The token is forwarded as is: the resolver does not decode or verify it,
  and Core does. In GitHub Actions, request an OIDC token for your audience (`permissions: id-token: write`) into
  `DIAL_ID_TOKEN` and set `bearerToken: "@{env.DIAL_ID_TOKEN}"`. Neither credential is ever
  printed.
- **Files first.** The files are written as usual; apply runs after them. The
  pushed body is the resolved JSON document whatever `--format` is, so
  Terraform conversions never reach it.
- **One `PUT` per resource**, `/v1/<collection>/<bucket>/<path>` with the
  credential header, which creates or updates, so re-running converges. The
  bucket and path are the document's `metadata.bucket` and `metadata.path`,
  the same values the Terraform output uses (Core allows only `platform` for
  the kinds it manages). A Core that answers the first
  request as a missing endpoint (404, 405, 501) gets the whole run as one
  `POST /v1/admin/apply` batch instead.
- **Dependency order.** A resource follows the resources of the run it refers
  to: roles before the keys, models and routes that name them, a catalog schema
  before the models that use its `$id`. Otherwise the order is CatalogSchema,
  Role, Key, Model, Route, the other kinds, then by name. A reference cycle is
  an error; a reference to something not in the run is not checked.
- **Failures.** A failed push does not stop independent resources; everything
  that depends on it, directly or not, is skipped. The run prints what was
  applied, failed and skipped and exits non-zero. If Core cannot be reached, the
  rest is skipped. Nothing is rolled back or deleted from Core.
- **Connection.** Connection errors and 502/503/504 are retried up to three
  times; any other error is not. Redirects are not followed. Plain `http://` is
  allowed (the local Core is `http://host.docker.internal:8081` from the devcontainer) and warns for a host
  that is not local. Request bodies, headers and the key are never printed.
- **`--validate` cannot be combined with apply.**

## Version pinning

A consumer opts into version pinning, mirroring how it pins the catalog:

```yaml
resolver:
  ref: 0.1.0
```

The resolver refuses to run when its own version doesn't match, before writing
anything:

```
Error: config pins resolver 0.2.0, but this is ai-dial-catalog-resolver v0.1.0
       check out 0.2.0 of the resolver, or update resolver.ref in the config
```

`ref` must be a release tag. Pinning exists to make a run reproducible, so a
branch or a bare SHA cannot satisfy it and is rejected the same way a wrong
version is. Unpinned is the default: with no `resolver.ref` the check is
skipped, which is also the supported way to develop against a working copy.

Releases follow the DIAL
[branching strategy](https://github.com/epam/ai-dial/blob/main/CONTRIBUTING.md#branching-strategy):
`development` is the single upstream branch, each supported release has a
`release-<major>.<minor>` branch, and each release is tagged
`<major>.<minor>.<patch>` with no `v` prefix (a leading `v` in `resolver.ref`
is still ignored). Patches land on `development` first and are cherry-picked
into the release branch. The pin check compares against `__version__` in
`resolve.py`, so it must match the tag a release is cut from. The first public
release is `0.1.0`; bump `__version__` in the commit that cuts each release.

## Pipeline

One pass handles every kind:

```
catalog documents (recursive scan, kind from the `kind:` field)
    ↓  include / exclude          per kind, from resources.<section>
    ↓  group fragments            per kind, in the listed order
    ↓  resources/ layers          overrides merged last; standalone documents added
    ↓  default bucket             metadata.bucket, for kinds that have one
    ↓  kind checks                role: allowed fields, value types;
                                  CatalogSchema / ApplicationTypeSchema: `$id`
    ↓  reference expansion        @{env.VAR}, @{spec.field}; fatal if unset/missing
    ↓  placement checks           metadata.bucket / path valid; no two documents share one
    ↓  kind preparation           role: drop "unlimited" values
    ↓  links (tf, tf.json)        references to resolved resources become links
resolved/<kind>.<name>.<format>
```

Nothing is written until every document has resolved and rendered, so a failing
document leaves the output directory as it was.

### One config per environment

Everything environment-scoped (`output`, `resourcesPath`,
`resources`) sits at the config's own root: the whole config *is* one
environment's settings.

```yaml
resourcesPath: resources/
output:
  path: resolved/
  format: tf
resources:
  models:
    include:
      select: '.labels.tier == "prod-*"'
    groups:
      - name: eu-region
        select: '.labels.region == "eu"'
```

`resourcesPath` defaults to `resources/` and `output.path` to `resolved/`, both
under the project root. For two environments, write `dev.yaml` and `prod.yaml`
with different `output.path` (and `resourcesPath`, for example
`[resources/common/, resources/prod/]`) settings and run the resolver with each.
An `environments` key is a configuration error.

## Setup

```bash
poetry install --no-root   # Poetry 2.x; make install does the same
```

With `POETRY_VIRTUALENVS_IN_PROJECT=true` (the devcontainer sets it) the environment is `.venv`.
`resolve.py` re-execs itself under `.venv` when the interpreter it was started
with lacks the dependencies, so `python3 resolve.py` works without activating
anything. If there is no venv it prints the setup commands.

A devcontainer (`.devcontainer/`) provides Python 3.14, `yq`, `jq`, `ruff` and
Claude Code, and creates the venv on first start. A local DIAL Core to apply
resolver output against (`dial-core/`) runs on the host, started with
`dial-core/core.sh up`, and is reached from the devcontainer at
`http://host.docker.internal:8081`; see [dial-core/README.md](dial-core/README.md).

Notes on the development environment:

- The devcontainer is a single container built from `.devcontainer/Dockerfile`
  (no compose). It expects `~/devcontainer.env` on the host (`GIT_USER_NAME`,
  `GIT_USER_EMAIL`, `GH_TOKEN`) and maps `host.docker.internal` to the host, so
  it can reach a Core started there.
- Rebuild from the host (needs `@devcontainers/cli`), then open a shell:

  ```bash
  devcontainer up --workspace-folder . --remove-existing-container --build-no-cache
  devcontainer exec --workspace-folder . bash
  ```

  In VS Code: **Dev Containers: Rebuild and Reopen in Container**. Drop
  `--build-no-cache` for a faster rebuild.
- Core runs on the host, not in the devcontainer. Start it **on the host** with
  `dial-core/core.sh up` and stop it with `dial-core/core.sh down`. Inside the
  devcontainer it is `http://host.docker.internal:8081` (`dial-core/core.sh url`
  prints it; `CORE_URL` overrides) and from the host `http://localhost:8081`.
- To change the Core version, set the new tag on `image: epam/ai-dial-core:<version>`
  in `dial-core/docker-compose.yml` (and the version mentioned in
  `docs/ARCHITECTURE.md`), then run `dial-core/core.sh up` on the host. It recreates
  Core and warns if the running version differs from the pin; the devcontainer needs
  no rebuild. Core's state in `dial-core/core-data/` is kept, so empty it too if the
  new version needs a clean start. The integration test warns (`test_core_version`)
  until the running Core matches the pin.
- `source dial-core/.env` exports `TF_VAR_aidial_api_key`, `TF_VAR_aidial_base_url` and
  `TF_VAR_aidial_role_bucket` for `terraform apply` against the local Core. The key is a public demo key; never
  reuse it elsewhere.
- Reset Core's state by stopping it and emptying `dial-core/core-data/` (keep
  `.gitkeep`). The home volume `ai-dial-catalog-resolver-home` persists the venv,
  Terraform plugin cache and shell history across rebuilds.
- The unit tests (`pytest tests/`) never need Core.

## Tests

```bash
.venv/bin/python -m pytest tests/          # ~770 tests, ~2 min (make test adds coverage)
```

| | |
| --- | --- |
| `tests/test_resolve.py` | unit tests for merge, selectors, templating, YAML semantics |
| `tests/test_kinds.py` | the kind registry, the Role checks and the reference registry |
| `tests/test_links.py` | links between resources: the name index, HCL and Terraform JSON output, literal fallback, the setting, cycles |
| `tests/test_resources.py` | documents, selection, layering, output and schema validation, through the CLI |
| `tests/test_schemas.py` | the generated schemas, the generator, and the pins that keep them in step with Core |
| `tests/test_image.py` | the Dockerfile `COPY` lines cover every module and schema file the resolver needs |
| `tests/test_terraform.py` | unit tests for the HCL/JSON renderers: key mapping, escaping, fmt alignment |
| `tests/test_terraform_schema.py` | provider schema loading, resource lookup, type-driven key mapping, the unknown-key warning |
| `tests/test_catalog_source.py` | local/git/archive catalogs against localhost servers: refs, tokens, redirects, unsafe archives, env references |
| `tests/test_pipeline.py` | end-to-end runs over `tests/fixtures/`, a synthetic catalog + consumer repo: templating, secrets, formats, version pinning |
| `tests/test_core_integration.py` | opt-in: resolves an external project, applies it to a local DIAL Core and reads it back (see below) |
| `tests/refresh_provider_schema.sh` | tool, not a test: re-exports the provider schema fixture and records the provider version. Needs `terraform` and `jq` |
| `tests/check_parity.py` | tool, not a test: asserts YAML parsing matches `yq`. Needs `yq` and `jq` on PATH |

The fixture repo is deliberately small, so the suite needs no real catalog or
consumer checkout. `tests/fixtures/consumer/config.yaml` configures
`resources.models` (selection, groups, Terraform settings); the role, key and
route documents are standalone files under `resources/`, and the other kinds
(`core-resources/`) are exercised by tests that build their own config.

### Testing against a local DIAL Core

`tests/test_core_integration.py` is skipped unless `DIAL_CORE_TEST_DIR` is set.
It copies that consumer project (a directory with `config.yaml`, or the config file), resolves it
as `tf.json` and `tf`, applies each with the `epam/aidial` provider to the local Core in
`dial-core/`, reads every resource back over REST, expects an empty second plan,
destroys it, and checks both formats gave the same state. It also checks that `json` and `yaml` agree.
Needs `terraform` and network access for the provider.

```bash
DIAL_CORE_TEST_DIR=/path/to/consumer .venv/bin/python -m pytest tests/test_core_integration.py -v
```

| variable | default |
| --- | --- |
| `DIAL_CORE_TEST_DIR` | unset: skipped |
| `DIAL_CORE_TEST_URL` | `$TF_VAR_aidial_base_url`, else `http://host.docker.internal:8081` |
| `DIAL_CORE_TEST_API_KEY` | `$TF_VAR_aidial_api_key`, else the demo key |
| `DIAL_CORE_TEST_VERSION` | the image tag pinned in `dial-core/docker-compose.yml` |
| `DIAL_CORE_TEST_OPENAPI` | unset: fetch `docs/open_api_core.yaml` of the running version from GitHub (cached in `tests/.cache/`) |
| `DIAL_CORE_TEST_CATALOG` | unset: the project's `catalog.location`, else the resolver default |
| `DIAL_CORE_TEST_CATALOG_REF` | unset: the project's `catalog.ref` |
| `DIAL_CORE_TEST_CATALOG_PATH` | unset: the project's `catalog.path` |
| `DIAL_CORE_TEST_CATALOG_TOKEN_ENV` | unset: the project's `catalog.tokenEnv` (default `CATALOG_TOKEN`) |

The catalog variables are written into the scratch copy of the config, so one project can be
tested against any catalog (a local directory, a git URL or an archive). The token itself is read
from the environment variable the config names, e.g.
`DIAL_CORE_TEST_CATALOG=$PWD/tests/fixtures/catalog` (what CI does).

`tests/consumers/local-core/` is a ready consumer for this: a catalog (the resolver default, or the synthetic `tests/fixtures/catalog` through `DIAL_CORE_TEST_CATALOG`)
plus a standalone role, key and route that apply cleanly to the local Core.
`tests/consumers/selected/` covers selection and layering instead: label selectors with `&&`/`||`/`!=`,
`names`, `exclude`, a group, an override, and a standalone model, roles, keys, routes and catalog schema.

```bash
DIAL_CORE_TEST_CATALOG=$PWD/tests/fixtures/catalog DIAL_CORE_TEST_DIR=tests/consumers/local-core .venv/bin/python -m pytest tests/test_core_integration.py -v
```

A walkthrough of this use case is in [docs/LOCAL_CORE_TESTING.md](docs/LOCAL_CORE_TESTING.md).

The running Core's version comes from its `/version` endpoint. A different version than
`DIAL_CORE_TEST_VERSION`, or a `DIAL_CORE_TEST_VERSION` other than the pin, is a warning, not a failure.
The REST paths used are checked against the OpenAPI document of the version actually running.
The project must apply cleanly to the local Core: its resources must use a bucket Core allows
(`platform`), declare any Terraform variables they reference, and keep a relative
`catalog.location` inside the project. CI runs it for both `tests/consumers/` projects against a Core started from `dial-core/`
(`.github/workflows/core-integration.yml`), with `DIAL_CORE_TEST_CATALOG` pointing at `tests/fixtures/catalog`.

`check_parity.py` takes directories, defaulting to the fixtures:

```bash
.venv/bin/python tests/check_parity.py ../consumer-repo ../models-catalog
```

Run it after touching `yamlcore.py`. That module exists because this resolver
replaced a `yq`-based shell pipeline and has to read YAML the way go-yaml does
— most importantly leaving `displayVersion: 2025-08-07` a string rather than
resolving it to a date, which every Python YAML library does by default and
which twelve catalog files depend on.

## Verifying a consumer repo

A consumer's `resolved/` directory is generated output that is checked in, so CI can
assert it is current without this repo owning any consumer's data:

```bash
cd consumer-repo
for config in dev.yaml prod.yaml; do
  ../ai-dial-catalog-resolver/resolve.py --config "$config"
done
git diff --exit-code resolved/
```

A non-empty diff means someone changed a model, group or override without
re-resolving.

## References

Any string value in a resolved document, of any kind, may contain references, expanded
last, just before the file is written (all output formats). The config's
`resourcesPath` and `output.path` settings accept them too:

| Syntax | Meaning |
|---|---|
| `@{env.NAME}` | the process environment variable `NAME`; fatal if unset |
| `@{spec.displayName}` | another field of the same document, by dotted path, read from the final merged document |
| `@@{` | a literal `@{` |

Field references may chain and must end in a scalar; a missing target, a map or
list target, a cycle, or an unterminated/empty `@{` is an error. A string that
is exactly one reference keeps the target's type (`@{spec.maxTokens}` stays an
integer); otherwise the value is embedded as text. Environment values are never
re-scanned, and keys are not expanded.

The delimiter is deliberately not `${...}`, `{{...}}` or `%{...}`: those pass
through untouched so Terraform, Helm or shell placeholders can be left in the
output for a downstream tool. The `tf` renderer writes them unchanged, so
`key: "${var.ai_proxy_key}"` reaches Terraform as an interpolation, exactly as
in `tf.json`. To keep a literal `${` or `%{`, write Terraform's own escape,
`$${` or `%%{`, in the source.

**Migrating from v1:** `${env.VAR}` is no longer expanded and now passes through
literally. Replace it with `@{env.VAR}` in groups and resources.

**Migrating from v3:** the `tf` renderer no longer escapes `${` and `%{` in
string values. A description or other text that contains either as plain text is
now evaluated by Terraform; write `$${` or `%%{` for a literal. Attribute keys
are still escaped.

**Also migrating from v3:** `{env}`, `{name}`, `{spec.overrideName}`,
`{bucket}` and `{path}` are no longer expanded anywhere. In model data
(`spec.endpoint`, `upstreams[].endpoint`, any string) they pass through
unchanged; in the path settings (`resourcesPath` and `output.path`) they are an
error that names the setting and its replacement. `@{}` references are the only
templating:

| Was | Now |
|---|---|
| `{spec.overrideName}` | `@{spec.overrideName}` (fatal if the field is missing; there is no fallback to `spec.name`) |
| `{env}` | a literal environment name, or `@{env.NAME}` |
| `{name}`, `{bucket}`, `{path}` in the Terraform settings | removed with the settings; see below |
| `endpointTemplate: ...` | removed and rejected with an error; set `spec.endpoint` in a group fragment instead |


## Migrating to 0.2

A config now describes exactly one environment, and each removed construct fails
with an error that names its replacement:

| Was | Now |
|---|---|
| `environments: {dev: ..., prod: ...}` | one config file per environment (`dev.yaml`, `prod.yaml`) with the keys at the root; `environments:` is an error |
| `--env dev` | `--config dev.yaml` |
| `--all` | run the resolver once per config file, for example `for c in dev.yaml prod.yaml; do resolve.py --config "$c"; done` |
| `@{run.env}` | the environment name written literally, or `@{env.NAME}`; any `@{run.*}` is an error |
| default config `config/ml-platform.yaml` | default `config.yaml` in the current directory |
| project root = parent of the config's directory | project root = the config's directory, so keep configs at the repo root beside `groups/` |
| default `env.path` `envs/@{run.env}/`, `output.path` `resolved/@{run.env}/` | `resources/` and `resolved/`; set both explicitly to keep other directories |

The resource-kind registry changes the layout and the output too, and each old
construct is likewise rejected with a message naming its replacement. Migrate in
this order:

1. Move `envs/<env>/*.yaml` overrides and `envs/<env>/roles/*.yaml` into
   `resources/` (any file names; subdirectories are fine). Every document needs
   `apiVersion`, `kind` and `name`, and a role file no longer has to be named
   after its role. Replace `env.path` with `resourcesPath` if it was set.
2. Move top-level `include`, `exclude` and `groups` under `resources.models`.
   Roles are no longer selected from the catalog unless `resources.roles.include`
   asks for them.
3. Delete every `resources.<section>.terraform` block, and `terraform.resourceType`
   and `name`: the resource type is fixed per kind and the provider computes
   `name`. Only `terraform.schema` and `terraform.linkReferences` stay in
   `terraform`. An empty block is an error too.
   `bucket` and `path` are not settings any more: give every resource a
   `metadata.path` (see [Placement](#placement-metadata)). One group with
   `metadata: {path: "@{name}"}` per kind restores the old layout, and the
   default bucket is `platform`.
4. Delete the old `resolved/` tree once: pruning only removes files a previous
   manifest lists, so 0.1 files (`<model>.json`, `roles/`) are never removed for you.
   Pruning is now opt-in (`output.prune: true`, see
   [Pruning stale output](#pruning-stale-output-outputprune)); earlier 0.2
   builds deleted stale `<kind>.<name>.<fmt>` files on every run, so set it if
   you relied on that.
   Output is now `<kind>.<name>.<fmt>` (`model.<name>.<fmt>`,
   `role.<name>.<fmt>`) and `json`/`yaml` role files hold
   the bare `spec` instead of a `{name: spec}` wrapper. Update anything that reads
   the old names, such as Terraform modules and scripts.
5. Switch every document and group file to `apiVersion: catalog.dialx.ai/v1alpha1`;
   `models.dialx.ai/v1alpha1` is rejected.
6. Check that the catalog works with the new scan: `catalog.path` now defaults
   to the catalog root, every non-hidden YAML file under it must be a resource
   document with a `kind`, and `catalog.schema` and `roles.schema` are rejected.
7. Terraform users: the provider resources are `aidial_model` and `aidial_role`
   from `epam/aidial`; output for the earlier `dial_*` names is gone, so update
   the Terraform modules that consume it.
8. Docker users: there is no `--env` or `--all`. Mount the project root (the
   directory that holds the config file) as the working directory and pass
   `--config <file>`, relative to it.
9. The new kinds (CatalogSchema, Key, Route, ApplicationTypeSchema, Application, ToolSet, Interceptor, Translator and Alias) are
   opt-in. Only Models are selected from the catalog by default; add
   `include` under `resources.<section>` to take others from the catalog, or put
   standalone documents in `resources/`.

Role `limits` keys are no longer checked against the resolved models, and the
warnings about roles that nothing references are gone. To roll back, check out
the 0.1.x release of the resolver and restore the old config (a `resolver.ref`
pin only works once `__version__` matches the tag; see
[Version pinning](#version-pinning)).

## Known gaps

- **The catalog is re-fetched on every run.** There is no cache, so a remote
  `catalog.location` costs a download each time.
- **Catalog sources are HTTPS git and HTTPS archives only.** No SSH, S3 or local
  archive files. Archives support a Bearer token only, not another header name,
  so a token that needs another header (such as a GitLab job token, which needs
  `JOB-TOKEN`) works for git only.
- **Validation is partial and warns by default.** Every kind except
  CatalogSchema and ApplicationTypeSchema, and group envelopes, are checked
  against generated schemas, but only as warnings until `validate: error` is
  set. Objects are not closed, so a misspelled property is not reported. A
  Group's `spec` is not checked.
  Role structure and the `$id` of schemas are still checked by hand-written rules.
- **Placement is checked, not reconciled with Core.** `metadata.path` has no
  default and a group path that is the same for every document is a collision
  error. Selectors see `metadata` before `@{...}` expansion, and
  `include`/`exclude` only the values a catalog document carries itself.
- **No cross-reference checks.** A reference that names nothing is not
  reported: a role's `limits` key, a model's `userRoles` or `catalogSchemaId`, a
  route's `userRoles`, a key's `role`/`roles`, an application's
  `applicationTypeSchemaId` or `interceptors`. Resolving this means checking
  references between kinds, which is future work.
- **Only some references become Terraform links.** Schema ids, the roles named
  by `userRoles`, a key's `role`/`roles` and an alias's target do; an
  application's or toolset's `interceptors` and `dependencies`, a role's
  `limits` keys and `grantedKeys` stay plain strings. See
  [Links between resources](#links-between-resources).
- **The provider schema is a file you publish.** `terraform.schema` removes the
  resolver release from keeping up with the provider, not the need to refresh
  the exported file. It is not used to validate the spec (required, computed
  or sensitive attributes, leaf types), and a URL is fetched anonymously.
- **`--format yaml` is not byte-identical to `yq -P`**, only semantically
  equal. Nothing currently depends on the exact bytes; the default is JSON.
- **An Alias cannot use Core's admin apply batch.** Core 0.50.1 answers
  `Unknown kind: Alias`, so `--apply` pushes aliases only through the
  per-resource `PUT`. A new kind is a registry entry in `kinds.py`; see
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
- **Apply is for testing.** The `integration-jwt` job of the Core integration workflow checks the bearer
  path against a throwaway Core that verifies GitHub Actions OIDC tokens, and blocks the pull request when it fails (it
  is skipped for fork and Dependabot pull requests, which get no OIDC token). Apply has no remote deletion, no rollback and no drift
  detection, and the batch fallback uses Core's `/v1/admin/apply`, which is
  marked preview. Only references named in `kinds.py` order the push; the
  cross-reference gap above applies to it too.
- **The selector grammar is narrow**: `.<path> (==|!=) "<value>"` clauses joined
  by `&&` and `||` (`&&` binds tighter, no parentheses), with `*` globbing. No
  numeric comparison, and the path charset excludes `-`. Unsupported selectors
  fail loudly.
