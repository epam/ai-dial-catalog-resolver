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
| `--validate` | check every resolved document and group file against its [schema](docs/SCHEMAS.md#schemas-and-validation), report violations as errors and exit without writing output |
| `--apply` | after writing the files, [push the resolved documents to a DIAL Core](docs/APPLY.md#applying-to-a-dial-core-testing-only) (testing only); same as `apply.enabled: true` |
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
[Schemas and validation](docs/SCHEMAS.md#schemas-and-validation)),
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
that value becomes a [link](docs/TERRAFORM_OUTPUT.md#links-between-resources) to the schema. A literal `@{` in a schema (a `pattern` or `default`) is a reference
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

The resolver ships JSON Schemas (draft 2020-12) for the authoring documents of every kind except the two schema kinds, and for the `Group` envelope. Print one with `resolve.py --print-schema model`; `validate: warn | error | off` (default `warn`) controls checking. Details, the schema list and how to regenerate them: [docs/SCHEMAS.md](docs/SCHEMAS.md).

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
no manifest, so it deletes nothing; remove older stale files once by hand. A manifest that is not valid, or that
lists anything but a bare file name, stops the run before any file is touched:
fix or delete it. Give each config its own `output.path`: configs that share a
directory would share one manifest. With `prune: false` no manifest is written and
an existing one is left as it is.

### Terraform output

`tf` and `tf.json` render the same attribute map through two emitters. The resource type is fixed per kind, `bucket` and `path` come from the document's [`metadata`](#placement-metadata), and `name` is never written. Naming rules, links between resources, prices, upstream authentication and the provider schema: [docs/TERRAFORM_OUTPUT.md](docs/TERRAFORM_OUTPUT.md).

## Applying to a DIAL Core (testing only)

For small, throwaway test environments the resolver can send what it resolved to a running DIAL Core (`apply.enabled: true` or `--apply`), with no Terraform. It is off by default and not meant for production. Configuration, ordering and limits: [docs/APPLY.md](docs/APPLY.md).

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
.venv/bin/python -m pytest tests/          # unit tests, no Core needed (make test adds coverage)
```

Fixtures, the yq parity check and the local DIAL Core integration tests: [docs/TESTING.md](docs/TESTING.md).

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

`${env.VAR}` is not expanded by the resolver: it passes through literally. Use
`@{env.VAR}` in groups and resources.

Text such as `{env}`, `{name}` or `{spec.x}` (single braces) is never templated; it
passes through unchanged in model data, and in the path settings (`resourcesPath` and
`output.path`) it is an error that names the setting. `@{}` references are the only
templating.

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
  [Links between resources](docs/TERRAFORM_OUTPUT.md#links-between-resources).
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
