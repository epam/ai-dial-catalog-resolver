# Architecture: ai-dial-catalog-resolver

This document describes how the resolver is built and why. It is written for
architects and reviewers who need the shape of the system and the reasoning
behind it, and for maintainers who need a map before changing it.

It describes the system **as built**. Usage and configuration reference live in
the [README](../README.md), contributor rules in [AGENTS.md](../AGENTS.md), and
normative behaviour, where it has been specified, in
[`openspec/specs/`](../openspec/specs/). This document links to those rather
than repeating them.

Code is referenced by file and function name (`resolve_environment` in
[`resolve.py`](../resolve.py)), never by line number.

## 1. Purpose and scope

DIAL deployments need one configuration document per resource (model, role, ...), per environment.
Most of a model's definition is shared across teams and environments (its type,
limits, pricing, interfaces); a small part is not (which models a team exposes,
which upstreams and keys serve them, per-environment tweaks, which roles may
use them).

The resolver separates the two. A shared **models catalog** holds base model
definitions. Each team's **consumer repo** holds only what differs: selection
rules, reusable group fragments, overrides and their own resources. The
resolver combines them into one resolved file per resource, in `json`, `yaml`,
`tf` (HCL) or `tf.json`.

**What it is**

- A standalone, versioned CLI (`resolve.py`) run from inside a consumer repo.
- A pure function of its inputs: config, catalog, consumer files and process
  environment in; resolved files out. No state is kept between runs.
- A port of an earlier `jq`/`yq` shell pipeline (`resolve.sh`), whose semantics
  it deliberately preserves (section 6.1).

**What it is not**

- Not a deployer. It writes files; applying them (Terraform, DIAL Core config
  loading, Git commit) is the consumer's job. The one exception is the opt-in,
  testing-only push to a DIAL Core (section 4.11).
- Not a configuration store. Apart from the default catalog location, it holds
  no consumer configuration (section 7.2).
- Not a strict validator of model content. Authoring documents are checked
  against generated JSON Schemas, by default as warnings, and objects are not
  closed (section 4.5a); structure the pipeline depends on is checked by hand.

## 2. System context

```mermaid
flowchart LR
    subgraph shared["Shared"]
        catalog[("Models catalog<br/>local dir, HTTPS git<br/>or HTTPS archive")]
        pschema[("Provider schema export<br/>terraform providers schema -json<br/>optional, local or HTTPS")]
    end
    subgraph consumer["Consumer repo (per team)"]
        config["config.yaml<br/>(one per environment)"]
        groups["groups/*.yaml"]
        envs["resources/**/*.yaml<br/>(overrides, roles, ...)"]
    end
    procenv[/"Process environment<br/>@{env.NAME} values, CATALOG_TOKEN"/]
    resolver["ai-dial-catalog-resolver<br/>resolve.py (CLI or Docker image)"]
    out["resolved/&lt;kind&gt;.&lt;name&gt;.&lt;fmt&gt;"]
    tf["Terraform with epam/aidial provider<br/>(aidial_model, aidial_role, aidial_catalog_schema, aidial_key, aidial_route)"]
    dial["DIAL / other JSON or YAML consumers"]

    catalog --> resolver
    pschema -.-> resolver
    config --> resolver
    groups --> resolver
    envs --> resolver
    procenv --> resolver
    resolver --> out
    out -- "tf, tf.json" --> tf
    out -- "json, yaml" --> dial
```

The resolver talks to the network only for a remote catalog and a remote
provider schema, both over HTTPS. Everything else is local file I/O.

The consumer usually commits `resolved/` and checks in CI that re-resolving
produces no diff (README, "Verifying a consumer repo"). Output that embeds
`@{env.NAME}` secrets must not be committed; Terraform references such as
`${var.key}` pass through instead (section 6.2).

## 3. Inputs and outputs

### 3.1 Consumer repo layout

The **project root** is the directory holding the config file
(`consumer-repo/` for `consumer-repo/dev.yaml`). Every relative path in the
config resolves against it, whatever the current directory is, so the resolver
can live anywhere. One config file describes one environment; a repo with
several environments keeps one config file per environment.

```
consumer-repo/
  config.yaml                    # -c/--config; default path shown
  resources/**/*.yaml            # overrides and standalone resources (resourcesPath)
  groups/<group>.yaml            # kind: Group     (groupsPath)
  resolved/<kind>.<name>.<fmt>   # output          (output.path)
```

The three directories are flat: no per-kind subdirectories, and file names and
folders never decide a document's kind or name. Catalog documents, consumer
documents and groups share one envelope: `kind`, `apiVersion`
(`catalog.dialx.ai/v1alpha1`, the only accepted value), `name`, and the
mergeable `labels`, `metadata` (where the resource lives in Core, section 4.5b)
and `spec`.

### 3.2 Config model

A config states only what it changes. Every global setting falls back to
`DEFAULTS` in [`resolve.py`](../resolve.py), read through `setting()`; the
Terraform settings of each kind fall back to that kind's entry in
[`kinds.py`](../kinds.py). The README documents each key.

| Area | Keys | Notes |
|---|---|---|
| Resolver pin | `resolver.ref` | Optional; see section 8.2 |
| Catalog | `catalog.location`, `ref`, `path`, `source`, `tokenEnv` | See the [catalog-source spec](../openspec/specs/catalog-source/spec.md) |
| Paths | `groupsPath`, `resourcesPath` | Defaults `groups/` and `resources/`; `resourcesPath` is a directory or a list layered in order |
| Output | `output.path`, `output.format` | Defaults `resolved/` and `json`; `-f` wins over `output.format` |
| Per kind | `resources.<section>.include`, `exclude`, `groups`, `terraform` | `<section>` is the kind's section from `KINDS` (`models`, `roles`, `catalogSchemas`, `keys`, `routes`, `applications`, `toolsets`, `interceptors`, `translators`, `applicationTypeSchemas`) |
| Terraform | `terraform.schema`, `terraform.linkReferences` | The only global Terraform settings; used by `tf` / `tf.json` only |
| Apply | `apply.enabled`, `url`, `apiKey` or `bearerToken`, `timeout`, `insecure` | Off by default; exactly one credential, as an `@{env.NAME}` reference only. See section 4.11 |

A config describes exactly one environment, with every key at its root. An
`environments` map is an error, as is a legacy `base:` section, and so is every
setting an earlier release read (`REMOVED_SETTINGS`: top-level `include` /
`exclude` / `groups`, `env`, `terraform.resourceType` / `name` / `bucket` /
`path`, every `resources.<section>.terraform` block even when empty,
`catalog.schema`, `roles.schema`), each with a message naming its replacement.

### 3.3 Outputs

One file per resolved document, flat in `output.path`, named
`<kind>.<name>.<fmt>` with the kind in lowercase. `json` and `yaml` write the
bare `spec` for every kind. `tf` and `tf.json` write one resource of the kind's
Terraform resource type per file (section 4.8). The format is `-f`, else
`output.format`, else `json`. A kind with `terraform_resource = None` would be
json/yaml only: `check_terraform_kinds` fails a `tf`/`tf.json` run that resolved
one, before anything is rendered, written or pruned. Every registered kind has a
resource today, so it is a guard for the next kind the provider lacks.

Pruning is opt-in (`output.prune`, default `false`). When on, `read_manifest`
loads the previous `.resolver-manifest.json` from `output.path` before any file
is written (a malformed manifest or a non-bare-name entry is a hard error), the
documents are written, and `prune_output` deletes the listed files this run did
not write (never symlinks, missing files ignored) and writes the new manifest
(sorted names, no timestamp). Only recorded files are ever deleted, so a
directory shared with a README or `providers.tf` is safe, and a first run with no
manifest deletes nothing. With `prune: false` nothing is deleted and no manifest
is written.

## 4. Resolution pipeline

```mermaid
flowchart TD
    A["Parse CLI<br/>build_parser, main"] --> B["Load config<br/>run: yamlcore.load, check_pinned_version,<br/>reject legacy and removed settings"]
    B --> C["Open catalog once per run<br/>expand_catalog_setting, catalog_source.open_catalog"]
    C --> D["Global checks<br/>resolve_all: dirs exist,<br/>load_terraform_schema"]
    D --> G["Scan catalog and resource directories<br/>load_documents: envelope check, index by (kind, name)"]
    G --> H["Select per kind<br/>select_documents from resources.&lt;section&gt;"]
    H --> I["Classify consumer documents<br/>override / error / standalone"]
    I --> J{"For each document"}
    J --> K["Groups of its kind, then later layers<br/>rule_matches, deep_merge"]
    K --> L["Default bucket, kind validate, schema check,<br/>expand references, placement checks, kind prepare"]
    L --> M["Render<br/>render_document → yamlcore / json / terraform.render"]
    M --> J
    J -- done --> P["Unique placement<br/>check_unique_placement"]
    P --> N["Write files, optional manifest prune<br/>prune_output"]
    N --> O["Print provider-schema<br/>warnings (once per run)"]
```

Each stage below names its entry point and what it guarantees. A failed check is
a `ResolveError` (or `CatalogError` / `TerraformError`, converted to one), printed
as `Error: ...` with exit code 1.

### 4.1 Bootstrap and CLI

`_ensure_dependencies` runs at import time: if `ruamel.yaml` is missing it
re-executes the script under the repo's `.venv`, or prints the setup commands.
`build_parser` defines `-c/--config` (default `config.yaml`), `-f/--format` and
`--version`. `-e/--env` and `--all` stay in the parser as hidden flags whose only
job is to make `run` fail with a message naming `--config`.

### 4.2 Config load and version pin

`run` loads the config with `yamlcore.load`, takes the config file's directory as
the project root, rejects an `environments` key, and calls
`check_pinned_version`, which refuses to run if `resolver.ref` is set and does
not equal `__version__` (a leading `v` is ignored). A `base:` section is
rejected with a message naming its replacement.

### 4.3 Catalog acquisition

`expand_catalog_setting` expands `@{env.NAME}` in `location`, `ref` and `path`
(any other reference is an error). `catalog_source.open_catalog` is a context
manager that yields the catalog root for the whole run:

- **local**: a directory resolved against the project root, used in place.
- **git**: HTTPS only, through `dulwich`; shallow fetch first, full fetch when
  the ref is a commit SHA; ref lookup order is annotated tag, branch, tag, SHA.
  The checkout lands in a temporary directory with `.git` removed.
- **archive**: HTTPS `.zip` / `.tar.gz` / `.tgz`, downloaded with a timeout,
  extracted safely (section 6.4) and unwrapped from a single top-level
  directory.

`infer_source` picks the kind from the location when `catalog.source` is unset
and checks that an explicit `source` agrees with it. The token comes from the
variable named by `catalog.tokenEnv` (default `CATALOG_TOKEN`): HTTP Basic for
git, Bearer for archives. For git, the username is `x-access-token`
(`_git_username`), which GitHub accepts for any of its tokens, or `gitlab-ci-token`
when the token's value equals `CI_JOB_TOKEN` (the only username GitLab accepts for a
job token). `CI_JOB_TOKEN` is never used unless the consumer points a token variable at it. The temporary directory is removed
when the run ends, on success or failure.

Specified in [catalog-source](../openspec/specs/catalog-source/spec.md).

### 4.4 Global checks

`resolve_all` checks that the catalog and groups directories exist, rejects
`endpointTemplate`, and loads the provider schema once
(`load_terraform_schema`, only for `tf` and `tf.json`). The immutable run
context is passed to `resolve_environment`.

### 4.5 Documents and selection

`load_documents` reads every non-hidden `*.yaml` / `*.yml` under `catalog.path`
(default: the catalog root) and under each `resourcesPath` directory, in sorted
path order. `read_document` checks the envelope: a known `kind` from the
registry (`Group` is rejected), the one accepted `apiVersion`, a `name`, and no
top-level field beyond `apiVersion` / `kind` / `name` / `labels` / `metadata` /
`spec`.
Documents are indexed by `(kind, name)`; duplicates are errors.

`select_documents` keeps, per kind, the catalog documents matching `include` and
not `exclude` (`matches_selection`). Each of the two is `names` OR `select`.
Model is selected when `include` is absent; every other kind needs an explicit
`include`. An explicit `include` that selects nothing is an error.

`select` is a deliberately small grammar parsed by `selector_matches` and
`clause_matches`: `.<path> (==|!=) "<value>"` clauses joined by `&&` and `||`
(`&&` binds tighter, no parentheses), with `*` globbing (`glob_to_regex`).
Anything else is an `unsupported selector` error.

### 4.6 Layering

`resolve_documents` folds the `resourcesPath` directories, in order, into a
stack of layers per `(kind, name)`. A stack whose identity is a selected catalog
document is an override; one matching an unselected catalog document is an
error; one with no catalog match is standalone and its first layer is its base.

Each document is then built as: base, the groups of its kind (from
`resources.<section>.groups`, in order), then the later layers. `rule_matches`
is evaluated against the document's **already-merged** state, so an earlier
group can add a label that makes a later group match; a rule with neither
`names` nor `select` matches every document of the kind. `load_group_fragment`
reads `groups/<name>.yaml` and checks `kind: Group`, `apiVersion`, a `name` equal
to the rule name and no unknown top-level fields; only `labels`, `metadata` and
`spec` are returned. Merging uses `deep_merge` (section 6.1).

### 4.7 Reference expansion

`expand_references` runs on the final merged document, just before writing. It
resolves `@{env.NAME}`, `@{<dotted.path>}` within the same document, and the
`@@{` escape. Any `@{run.*}` is an error (`@{run.env}` was removed with
multi-environment configs). Secrets have no stage of their own: they are
`@{env.NAME}` values. Section 6.2 covers the rules.

Specified in [value-references](../openspec/specs/value-references/spec.md).

### 4.8 Rendering

Before any file is written, `render_document` turns every resolved document into
text, so a failing document leaves the output directory untouched. It
dispatches on format. `json` uses `json.dumps`; `yaml` uses `yamlcore.dump`;
`tf` and `tf.json` call `terraform.render` with the document's kind. The
resource type is `Kind.terraform_resource`; `bucket` and `path` are written from
the resolved document's `metadata` (`kinds.Resolved`), and `name` is never
written, because the provider computes it. json and yaml are the bare `spec`:
`metadata` only places a resource.

`terraform.render` builds one attribute map and emits it either as HCL
(`terraform fmt`-canonical) or as Terraform JSON, so the two formats cannot
disagree. Key naming is decided by the provider schema when `terraform.schema`
is set, and by built-in name rules otherwise (section 6.5). The resource label
is the document name with non-identifier characters replaced (`resource_label`).

Terraform runs have one more step before rendering, linking (section 4.8a).

Specified in [terraform-output](../openspec/specs/terraform-output/spec.md) and
[terraform-provider-schema](../openspec/specs/terraform-provider-schema/spec.md).

### 4.8a Links between resources

A resource that names another (a model's `catalogSchemaId`, a key's `roles`)
would otherwise be written as a string, and Terraform could create it before its
target. `resolve.link_context` therefore indexes the run once, before any
rendering (`terraform.build_link_index`): each target kind's `link_values` hook
lists the values that name a document (a schema's `$id`; a role's document name
and `roles/<bucket>/<path>` from its `metadata`), mapped to the
expression to link to (`aidial_role.<label>.name`), built from the same label
and resource type the target's own file uses. `terraform.link_references` then
runs on each converted body, replacing the values of the kind's `references`
(`kinds.Reference`: provider attribute and target kind) with `TerraformRef`,
element by element in lists. HCL writes the expression bare, and
`_unwrap_json_encode` writes `"${...}"` for `tf.json`, the same route
`JsonEncodeValue` takes. A value with no match stays a string. Each link is
recorded as an edge, and `check_no_cycles` runs after rendering and before
anything is written.

The pass is off for `json` / `yaml` and when `terraform.linkReferences` is
`false`. That setting is read by `resolve.link_references`, not `setting()`,
because `setting()` treats `false` as absent. Specified in
[terraform-output](../openspec/specs/terraform-output/spec.md).

### 4.5b Placement

`metadata.bucket` and `metadata.path` are the one source of a resource's place
in Core. The rule is data in the registry: `Kind.buckets` is the tuple of
buckets `metadata.bucket` may name, its first entry the default (`("platform",)`
for the six Terraform kinds), or `None` for the kinds where a bucket is
required and free-form. In `resolve_documents`, after the layers are merged,
`kinds.apply_default_bucket` fills the default once, so the schema check,
reference expansion, links, Terraform and apply all see an explicit bucket.
After `@{...}` expansion (`path` and `bucket` are templates), `kinds.check_placement`
fails a missing or disallowed bucket and a malformed path: empty, blank, leading
or trailing `/`, empty or `.`/`..` segment, control character, or any character
outside Core's name set (`CORE_SEGMENT`: letters, digits and `. _ % : @ [ ] ( ) -`,
so no `/`). Core's path is one URL segment and it answers 400 to a `/`
(Core 0.49.4, every collection); `tests/test_apply_contract.py` checks this live.
These are `ResolveError`s regardless of `validate`: an unplaceable resource must
not reach a Terraform file or a request. `check_unique_placement` then fails two
documents of one kind with the same `(bucket, path)`.

The pipeline hands renderers a `kinds.Resolved(kind, name, metadata, spec)` so
placement cannot be lost on the way. `tools/gen_schemas.py` writes the envelope's
`metadata` from the same `Kind.buckets` (`tests/test_schemas.py` checks they
agree). Selectors reach `.metadata.*` through the generic matcher; they see
unexpanded values, and `include`/`exclude` run before any group.

Specified in [resource-placement](../openspec/specs/resource-placement/spec.md).

### 4.9 Kind hooks

Kind-specific behaviour is two optional hooks on the kind's registry entry.
`validate(document, where)` runs on the merged document before references are
expanded; `prepare(spec)` returns the spec to write, after expansion. Role uses
both: `validate` allows only `limits`, `costLimit` and `share` in `spec` and
requires non-negative integers (`limits` and `costLimit` also accept
`"unlimited"`); `prepare` drops `"unlimited"` values. Role `limits` keys are not
checked against other documents. In Terraform output, the renderer's body hook
for Role wraps each `limits` entry and each `share` entry in `jsonencode()`, and Model's maps `type` to
the provider enum.
CatalogSchema has only a `validate` hook (a non-blank string `$id`); the renderer
writes its whole `spec` as `schema = jsonencode(...)` without converting keys
(`Kind.schema_spec`, shared with ApplicationTypeSchema). Key and Route have no
hooks: the generic conversion applies.

### 4.5a Schema validation

`resolve_documents` checks each merged document, after the kind's `validate`
hook and before references are expanded, against the schema named by
`schemas.name_for(kind)` (every kind but CatalogSchema and ApplicationTypeSchema); group files are
checked as envelopes when read (`load_group_fragment`, schema `group`).
Violations are collected, never raised on the spot. `report_violations` then
applies the `validate` setting (`warn` prints each, `error` fails the run before
any output is written, `off` skips the check), and `--validate` stops there,
with `error` forced. A schema is valid only if both output paths accept it: bare Core
JSON/YAML (the pinned Core version) and Terraform (the pinned `epam/aidial`
provider version), whose parameters are snake_case where the schemas are camelCase.
Bump or regenerate with both in view. The schemas are generated, not hand-written:
`tools/gen_schemas.py` takes `Model`, `Role`, `Key`, `Route`, `Application`,
`ToolSet`, `Interceptor`, `Translator` and `Alias` from the Core
OpenAPI of the version in `schemas/meta.json`, replaces the definitions
`overlay/overlay.json` corrects, adds the properties a kind's overlay `properties` list (Application's camelCase `externalServices`, `allowUserExternalServices`), opens the data keys (`features`, `defaults`,
`defaultHeaders`, `extraData`, `secretExtraData`), and relaxes every value to
accept `null` and, for scalars, an `@{...}` reference, because validation runs
on the layered, unexpanded document. The overlay alone says which properties a
kind requires (mirroring the provider's required attributes, so a valid document
always renders). Objects are left open, so unknown properties pass. A rule that
spans fields, such as an Application's endpoint/`mcp`/`function`/type-schema
choice, is not in the schema: the kind's optional `lint` hook returns messages
that join the schema violations, so `validate` decides what they cost (unlike
`validate`, which fails the run). A test fails when a kind other than the two
schema kinds has no schema.

### 4.10 Run-level warning

When a provider schema is in use, keys it does not describe are collected
across the whole run and reported in a single stderr warning at the end.

### 4.11 Apply to a DIAL Core

Opt-in (`apply.enabled` or `--apply`), testing only, and run last: after the
files are written, `resolve_environment` calls `apply_resolved`. Settings are
validated by `apply_settings` in `run`, before the catalog is fetched.

`apply_resources` turns each resolved document into an `apply.Resource`, placed
by the document's `metadata` (the same bucket and path the Terraform output
uses; `terraform.placement` only supplies the Role `name` that references use).
`apply.order` builds a dependency graph from each kind's `references`: a spec
key is matched to a `Reference.attribute` in snake_case, and its value to the
target kind's `link_values`, as the Terraform links are. Kahn's algorithm picks
among ready resources by kind tier (CatalogSchema, Role, Key, Model, Route,
then the others) and name, so the order is deterministic; a cycle is an error.

`apply.push` sends `PUT /v1/<collection>/<bucket>/<path>` (`Kind.collection`)
with the resolved spec. A failure skips transitive dependents and continues
with the rest; an unreachable server skips what is left. If the first answer is
404, 405 or 501 the whole plan goes to `POST /v1/admin/apply` as
`{kind, name, spec}` manifests named `<collection>/<bucket>/<path>`, where Core
calls ApplicationTypeSchema `Schema`. The module uses `urllib.request` only,
never follows a redirect (the credential header would go with it), and never
formats a body, header or credential into a message. `Settings` holds either an
`api_key` (sent as `Api-Key`) or a `bearer_token` (sent as `Authorization:
Bearer`), never both; `Settings.secret` is what gets scrubbed from messages. The
token is opaque: nothing decodes or verifies it.

The `integration-jwt` job of `.github/workflows/core-integration.yml` exercises the
bearer path: `dial-core/ci/` builds a Core image with JWT verification on
(GitHub Actions JWKS, fixed audience, admin only for this repository's
`repository` claim), the job applies `tests/fixtures/ci-apply/` with a GitHub
OIDC token, reads the resources back and checks that a missing or
wrong-audience token gets 401. It uses a baked image, not bind mounts, so it
also works against a remote Docker daemon. A failure blocks the pull request;
the job is skipped for fork and Dependabot pull requests, which get no OIDC
token. The same workflow's `integration` job runs `tests/test_core_integration.py`
for both `tests/consumers/` projects against the compose Core of `dial-core/`.

Specified in [core-apply](../openspec/specs/core-apply/spec.md).

## 5. Modules and dependencies

```mermaid
flowchart LR
    resolve["resolve.py<br/>CLI, config, pipeline,<br/>selection, merge, references"]
    schemas["schemas.py<br/>load, check and print<br/>the generated JSON Schemas"]
    kinds["kinds.py<br/>kind registry:<br/>Model, Role, CatalogSchema, Key, Route,<br/>Application, ToolSet, Interceptor,<br/>Translator, ApplicationTypeSchema"]
    catalog["catalog_source.py<br/>local / git / archive,<br/>auth, safe download"]
    terraform["terraform.py<br/>HCL and tf.json renderers,<br/>name rules, ProviderSchema"]
    apply["apply.py<br/>order and push to Core<br/>(testing only)"]
    yamlcore["yamlcore.py<br/>go-yaml-compatible<br/>load / dump"]
    ruamel(["ruamel.yaml"])
    dulwich(["dulwich"])

    resolve --> catalog
    resolve --> terraform
    resolve --> apply
    apply --> kinds
    apply --> terraform
    resolve --> kinds
    resolve --> schemas
    terraform --> kinds
    resolve --> yamlcore
    terraform -- "download (schema URL)" --> catalog
    yamlcore --> ruamel
    catalog --> dulwich
```

| Module | Owns | Public surface used by others |
|---|---|---|
| [`resolve.py`](../resolve.py) | Entry point and the whole pipeline: config defaults, document scanning, selection, layering, `deep_merge`, `expand_references`, writing, pruning, `__version__` | (none; it is the top) |
| [`kinds.py`](../kinds.py) | The registry: one `Kind` per resource kind (section, Terraform resource and defaults, selected-by-default, `validate` / `lint` / `prepare` hooks) | `KINDS`, `by_name`, `by_section`, `API_VERSION`, `KindError` |
| [`schemas.py`](../schemas.py) | Loading the generated `schemas/*.json`, checking a document against one, printing one; `CORE_VERSION` from `schemas/meta.json` | `check`, `dumps`, `name_for`, `NAMES`, `CORE_VERSION`, `SchemaError` |
| [`catalog_source.py`](../catalog_source.py) | Locating and fetching the catalog; HTTPS download with redirect and credential rules | `open_catalog`, `download`, `CatalogError`, `mask_url` |
| [`apply.py`](../apply.py) | Dependency order and the HTTP push to a DIAL Core: PUT per resource, admin apply batch fallback, retries, summary | `order`, `push`, `describe_plan`, `report`, `Resource`, `Settings`, `ApplyError` |
| [`terraform.py`](../terraform.py) | Turning a resolved spec into an `aidial_model` / `aidial_role` / `aidial_catalog_schema` resource | `render`, `load_schema`, `ProviderSchema`, `TerraformError` |
| [`yamlcore.py`](../yamlcore.py) | Reading and writing YAML exactly as `yq` (go-yaml v3) does | `load`, `loads`, `dump` |

Dependency rules that keep the modules separable:

- `kinds.py` imports neither `resolve.py` nor `terraform.py`; both read it.
- `terraform.py` never imports `resolve.py`. Templating reaches it as an
  `expand` callable, so there is one reference parser in the codebase.
- `resolve.py` contains no network code; it is in `catalog_source.py` (catalog
  and schema downloads, reused by `terraform.py` so the HTTPS and credential
  rules exist in one place) and `apply.py` (the push to Core, the only code
  that writes over the network). `apply.py` never imports `resolve.py`.
- `schemas.py` imports only `jsonschema`; the generator (`tools/gen_schemas.py`)
  and the overlay are dev-only and never imported by the resolver.

## 6. Cross-cutting concepts

### 6.1 Semantics inherited from jq / yq

The resolver replaced a shell pipeline, and consumer output was verified
byte-for-byte against it. Its jq semantics are kept and commented at each site:

- **Merge** (`deep_merge`): maps merge recursively, arrays are replaced, and a
  `null` on the right-hand side deletes the key. Inputs are deep-copied, so
  shared fragments are never mutated.
- **Alternative** (`alt`): `//` falls back on `false` as well as `null`. So in a
  selector, `.flag == "false"` never matches a real `false`.
- **Ordering**: catalog files are read in `find | sort` order; `keys` is sorted
  where `to_entries` keeps insertion order.

### 6.2 References and secrets

`@{...}` is the only templating syntax, used both in documents and in config
settings (`resourcesPath`, `output.path`, and with `env.`
only, the catalog settings). Key properties:

- **Resolved against the final merged document**, lazily with memoisation and
  cycle detection, so traversal order does not matter.
- **Typed**: a string that is exactly one reference to a scalar keeps the
  scalar's type; otherwise it is embedded as text. Map or list targets are an
  error.
- **Secrets are literal**: substituted environment values are never re-scanned,
  so a secret containing `@{` is safe. An unset variable is fatal.
- **Foreign placeholders pass through**: `${...}`, `%{...}` and `{{...}}` are
  left alone for Terraform, Helm or shell. Keeping a secret out of resolved
  files means leaving a `${var.x}` Terraform reference in the source.
- **Legacy placeholders** (`{env}`, `{name}`, `{spec.overrideName}`, ...) are
  errors in config settings, where they would silently become literal paths or
  bucket names, and pass through in model data.
- **`run.` is reserved**: every `@{run.<name>}` fails with an error naming the
  replacement, so a removed reference never falls through to a document field
  called `run`.

### 6.3 Error handling: fail loudly

Unsupported selectors, unknown model types, unset `@{env.NAME}`, unusable
provider schemas, unknown group fields, removed settings (`base`,
`endpointTemplate`, `environments`, `--env`, `--all`) and mismatched identities are all hard errors that name the
file and field. Three exception types (`ResolveError`, `CatalogError`,
`TerraformError`) cover user-facing failures, and `main` turns them into one
`Error:` line and exit code 1. Warnings are used only where the outcome deploys
harmlessly (role reference mismatches) or is intentionally tolerated (keys the
provider schema does not know).

### 6.4 Security

- **HTTPS only** for the catalog and the provider schema. SSH, scp-style and
  plain HTTP locations are rejected, so a token is never sent in clear text.
- **Tokens stay out of URLs, command lines and messages.** They are sent as
  headers, and every error passes through `mask_url` / `_scrub`.
- **Redirects** must stay on HTTPS, and `Authorization` is dropped on a
  cross-host redirect (`_SameHostRedirects`).
- **Archive extraction** rejects symlinks, absolute paths and `..` in zips, and
  uses tar's `filter="data"`.
- **No `git` executable**, so there are no subprocesses and no credential
  helpers.
- **Apply** sends the resolved documents, secrets included, to `apply.url`,
  so plain `http://` warns for a non-local host and `apply.insecure` warns when
  on. The key is an `@{env.NAME}` reference only, never on the command line,
  and no redirect is followed. Nothing printed holds a body, header or key.
- **Secrets in output**: `@{env.NAME}` values are written into resolved files
  by design. Whether those files may be committed is the consumer's decision.

### 6.5 Terraform key mapping

Model specs are camelCase and the provider is snake_case, but some values are
data whose keys must not be renamed. Two strategies are layered in one walker
(`to_snake_keys`):

- **Schema-driven** (`terraform.schema` set): `ProviderSchema` reduces each
  attribute's type to leaf, data (`map` / `dynamic`), object, or keyed object,
  and that decides renaming at every depth. A schema that is named but unusable
  is a hard error.
- **Name rules** (no schema, or a key the schema does not describe): snake_case
  everything, except the contents of `OPAQUE` keys (`features`, `defaults`,
  `defaultHeaders`, `extraData`, `secretExtraData`) and the first level of
  `ONE_LEVEL_OPAQUE` (`interfaces`). A conditional price's `if_true`/`if_false`
  are typed `dynamic` by the provider but hold rate fields, so
  `CONDITIONAL_PRICE_KEYS` converts them by name. An object `authType` is
  flattened to `auth_type`/`auth_header_name` before conversion
  (`_flatten_auth_type`), and a scalar top-level price is wrapped as
  `{rate: <price>}` (`_wrap_rates`), as provider 0.3.0 requires.

In both strategies, strings stay strings (prices are never round-tripped
through floats), `type` maps to the provider enum, and `${` / `%{` in values
pass through for Terraform to evaluate.

### 6.6 YAML parity

[`yamlcore.py`](../yamlcore.py) wraps `ruamel.yaml` in YAML 1.2 mode and
overrides the timestamp resolver, so `displayVersion: 2025-08-07` stays a string
as it does in go-yaml. A stock Python YAML loader would turn it into a date,
changing catalog values and breaking JSON output. `tests/check_parity.py`
checks this against `yq` itself.

## 7. Key design decisions

### 7.1 Port the shell pipeline, keep its semantics

Consumers already had committed output from `resolve.sh`. Re-implementing
merge, alternative and ordering semantics exactly let the Python port be
verified byte-for-byte against a golden tree. The port changed behaviour only
where the shell version crashed or misfired, as listed in `resolve.py`'s module
docstring. The cost is a few unintuitive rules (`false` treated like `null`),
which are documented where they are implemented rather than "fixed".

### 7.2 No configuration in the resolver

Every path derives from the config file's location, and every setting has a
default in one place (`DEFAULTS`, `terraform.DEFAULTS`). This lets one resolver
release serve any number of consumer repos and lets a consumer pin it like any
other dependency. The single deliberate exception is the default
`catalog.location` (the public `epam/ai-dial-resource-catalog` repository at `development`), chosen so that a
config with no `catalog` section works for the main deployment.

### 7.3 Fail loudly

A silent pass-through in a config generator produces a deploy that looks valid
and is wrong: a missing endpoint, a literal `{env}` bucket name, an empty
secret. Every removed or unsupported construct therefore gets an explicit error
that names its replacement, including removals that could have been silently
ignored.

### 7.4 HTTPS-only catalog fetching in pure Python

The target hosts (GitHub) are reached over HTTPS with a
token. Supporting only that, through `dulwich`, removes every external
executable, keeps tokens in headers rather than URLs or argv, and gives one
code path to secure. SSH users switch to the HTTPS URL. The catalog is
re-fetched every run; no cache was accepted as the price of reproducibility.

### 7.5 One templating syntax: `@{...}`

`${}`, `{{}}`, `%{}` and heredocs already belong to Terraform, Helm, shell and
HCL. A distinct delimiter lets those pass through untouched for downstream
tools, and one expander serves documents, config paths and Terraform settings,
so there is a single parser with one set of escaping and error rules.

### 7.6 A go-yaml-compatible loader

Matching `yq` matters more than using a library's defaults, because catalog
values must not change when the tool changes. Overriding one resolver in
`ruamel.yaml` was smaller and more checkable than any alternative, and
`check_parity.py` keeps the claim verifiable.

### 7.7 Provider schema decides; name rules are the fallback

Hand-maintained name rules drift behind the provider. When given the provider's
own `terraform providers schema -json` export, the renderer follows it for
every key it describes, and falls back to the name rules (with one warning) only
for keys the schema does not know, because a catalog may legitimately be ahead
of the provider. An explicitly configured schema that cannot be used is fatal,
since a silent fallback would hide exactly the drift the feature exists to catch.

### 7.8 Output is files, committed by the consumer

The resolver writes plain files and stops. Consumers review resolved output in
pull requests and gate on `git diff --exit-code resolved/`. That keeps the
resolver free of any deployment target's API and makes every change to a
model's effective configuration visible as a diff.

Exception: the opt-in, testing-only apply (section 4.11). It runs after the
files are written, so a failed push never loses output, and the Terraform path
stays the way to deploy anything real.

### 7.9 One config per environment

A config file describes exactly one environment, with every key at its root, and
the project root is the config's directory. Several environments mean several
config files and several runs. The 0.1 multi-environment constructs
(`environments`, `--env`, `--all`, `@{run.*}`, `env.path`) are listed in
`REMOVED_SETTINGS` and fail with a message naming the replacement, rather than
being ignored. This removed the per-environment merging and the run-environment
reference, and made the output of one run independent of the others.

### 7.10 One registry-driven pipeline for every kind

Kinds are entries in `kinds.py`; a document's kind comes only from its `kind:`
field, never from its folder. Selection, layering, merge, expansion, output and
pruning are kind-agnostic, and kind-specific rules sit in `validate`/`prepare`
hooks and its Terraform resource. Adding a kind is a registry entry (section 9), and
a kind the provider has no resource for would be json/yaml only.

### 7.11 Flat output named by kind

Each resolved resource is one file, `<kind>.<name>.<fmt>`, directly in
`output.path`, so models, roles and the other kinds share one directory and
cannot collide. Pruning, when enabled, deletes only files the previous run's
manifest lists and this run did not write, which is why 0.1 output
(`<model>.json`, `roles/`) is not removed automatically and must be deleted once
by hand.

## 8. Distribution and release

### 8.1 Docker image

The [`Dockerfile`](../Dockerfile) builds on `python:3.14-alpine`, installs
the locked runtime dependencies with Poetry in a builder stage, copies the six runtime modules and `schemas/` to `/app` and sets
`ENTRYPOINT ["python", "/app/resolve.py"]`. A new runtime module must be added
to its `COPY` line (`tests/test_image.py` fails when one is missing); `overlay/`
and `tools/` stay out of the image. Consumers mount their repo (the project root) read-only,
point `output.path` at a mounted output directory, pass `--user` and forward
secrets with `-e NAME`. See the [docker-usage spec](../openspec/specs/docker-usage/spec.md)
and the README. The resolver can also run directly from a sibling checkout with
a `.venv`. There is no pip package.

CI is in `.github/workflows/`, modelled on the other DIAL repositories and built on the
shared [`epam/ai-dial-ci`](https://github.com/epam/ai-dial-ci) workflows:

- `pr.yml` runs, on pull requests to `development`, the shared Python/Docker PR
  workflow (`make lint`, `make test`, ORT and Trivy scans, image build) and the Core
  integration workflow.
- `release.yml` runs, on pushes to `development`, the Core integration workflow and then
  the shared release workflow, which publishes the image to GHCR and Docker Hub,
  so users can pull it from either registry.
- `core-integration.yml` is the reusable workflow with the two Core jobs described above.
- `pr-title-check.yml` validates Conventional Commits titles; `dependabot-automation.yml`
  and `cleanup-untagged-images.yml` keep dependency updates and the registry tidy.

### 8.2 Versioning and branching

The project follows the DIAL
[branching strategy](https://github.com/epam/ai-dial/blob/main/CONTRIBUTING.md#branching-strategy):

- `development` is the single upstream branch. Work happens in feature
  branches, which are squash-merged; pull request titles follow
  [Conventional Commits](https://www.conventionalcommits.org/).
- Each supported release has a `release-<major>.<minor>` branch pointing at its
  head, created when a release is cut. None exists yet.
- Each release is tagged `<major>.<minor>.<patch>`, with no `v` prefix (none exists yet; the first is `0.1.0`). Versions follow semantic versioning.
- A merge to `development` produces the next minor version as an `-rc`
  (the next major for a `BREAKING CHANGE`).
- Patches are upstream-first: fix `development`, then cherry-pick into the
  release branch.

Consumers pin a release with `resolver.ref: <tag>`, checked by
`check_pinned_version` (section 4.2). Section 11 lists where the code does not
yet match this policy.

The Terraform provider release the renderer is tested against is a separate
version, `terraform.PROVIDER_VERSION`, kept in step with
`tests/fixtures/provider-schema.meta.json`.

## 9. Extension guide

| To add | Touch | Keep in mind |
|---|---|---|
| **Output format** | `FORMATS`, `render_document`, `TERRAFORM_FORMATS` if Terraform-like | `prune_output` works from the manifest, so a new suffix needs no pruning change. Add an end-to-end case in `tests/test_resources.py`. |
| **Resource kind** | One `Kind` entry in `kinds.py`, added to `KINDS`, with its `section` name, `include_by_default` (only Model today); a schema in `overlay/overlay.json` and `schemas/` if the kind has an authoring schema (then add it to `tools/gen_schemas.py` and `schemas.NAMES`); a body hook in `terraform._BODY_HOOKS` if its Terraform body needs one | The pipeline, selection, layering, output naming and pruning need no edits. Add a fixture document and cases for its checks; re-export the provider schema if it has a resource. A kind with no provider resource sets `terraform_resource=None`; `check_terraform_kinds` then keeps it out of Terraform runs. A kind whose whole `spec` is a JSON Schema sets `schema_spec=True` (section 4.9). |
| **Selector operator** | `_CLAUSE`, `clause_matches`; `selector_matches` for new connectives | Unsupported syntax must keep failing loudly; group rules share `rule_matches`. |
| **Catalog source kind** | `SOURCES`, `infer_source`, the kind branch in `open_catalog` in `catalog_source.py` | HTTPS only, token in headers, all errors through `_scrub`; tests serve fixtures from localhost and never touch the real default location. |
| **Reference kind** | `kind()` dispatch in `expand_references`; `expand_catalog_setting` if catalog settings should accept it | One expander for documents and config; secrets are never re-scanned. |
| **Reference field** | A `kinds.Reference(attribute, target)` in the source kind's `references` (the provider's snake_case attribute); if the target kind is new, its `link_values` and `link_attribute` | The attribute must hold a string or a list of strings. Add a case to `tests/test_links.py`. A field that can make two resources point at each other is caught by `check_no_cycles`. |
| **Placement rule for a kind** | `Kind.buckets` in `kinds.py` (allowed buckets, first is the default; `None` = required, free-form) | `tools/gen_schemas.py` reads it for the schema; add a fixture document with `metadata`. |
| **Terraform resource type** | The kind's `terraform_resource` in `kinds.py` | Re-export `tests/fixtures/provider-schema.json` with `tests/refresh_provider_schema.sh`. |
| **Apply to Core for a kind** | `Kind.collection` in `kinds.py`; its `references` and `link_values` order the push | `tests/test_apply_contract.py` checks every collection against the pinned Core's OpenAPI document. A kind whose PUT body is not its bare spec needs a body hook in `apply.py` (none today). |
| **Runtime module** | The module, plus the Dockerfile `COPY` line | Otherwise the image breaks while tests still pass. |
| **Pipeline feature** | `resolve_documents` or `resolve_environment`, a fixture case in `tests/fixtures/`, README | Update the README usage and "Known gaps", and this document. |

## 10. Testing strategy

- **Synthetic fixtures only.** `tests/fixtures/catalog/` (a few models) and
  `tests/fixtures/consumer/` (config, groups, `resources/` with an override
  and a role) cover the main features; keys, routes and the Core-only kinds have
  their own fixture documents, and `core-resources/` is used by tests that build
  their own config. No test depends on a real catalog or
  consumer checkout.
- **Layers.** `test_resolve.py` covers units (merge, selectors, references,
  YAML semantics); `test_kinds.py` the registry and Role checks;
  `test_resources.py` documents, selection, layering and output through the CLI. `test_terraform.py` and
  `test_terraform_schema.py` cover the renderers, key mapping and schema
  handling. `test_catalog_source.py` covers local, git and archive catalogs
  against localhost servers (refs, tokens, redirects, unsafe archives).
  `test_pipeline.py` runs end to end over the fixtures. `test_schemas.py`
  covers the checks, the generator on a synthetic OpenAPI document, the
  `CORE_VERSION` pin against `dial-core/docker-compose.yml`, and that the
  committed schemas equal a regeneration (skipped without the cached or
  fetchable Core OpenAPI). `test_image.py` guards the Dockerfile `COPY` lines.
- **External oracles, as tools rather than tests.** `tests/check_parity.py`
  compares YAML loading with `yq`, and must be run after touching
  `yamlcore.py`. `tests/refresh_provider_schema.sh` re-exports the provider
  schema fixture from a real provider release. A test asserts that HCL output
  is `terraform fmt`-clean when a `terraform` binary is available.
- **Local DIAL Core.** `dial-core/` is a dev-only docker compose stack (Core +
  Valkey, demo key) that runs on the host (`dial-core/core.sh`); the devcontainer
  reaches it at `http://host.docker.internal:8081`. It is for
  manually applying resolved Terraform output with the `epam/aidial` provider
  (`terraform.PROVIDER_VERSION`, 0.3.7); the Core image is pinned
  (`epam/ai-dial-core:0.50.9`, which is also `schemas.CORE_VERSION`). Only the
  opt-in `tests/test_core_integration.py` uses it (`DIAL_CORE_TEST_DIR`); besides
  applying output it probes Core's `/v1/admin/validate` with
  `tests/fixtures/core-probe.json` to confirm each kind's required properties.
  See the README.
- **Lint.** `ruff check` and `ruff format --check`.

Commands are in [AGENTS.md](../AGENTS.md).

## 11. Known limitations, risks and technical debt

### 11.1 Functional limitations

The README's "Known gaps" section is the consumer-facing list: no catalog
cache, HTTPS-only sources, schema validation that is partial and only warns by
default, a
provider-schema file that must be refreshed by hand, `--format yaml` not
byte-identical to `yq -P`, a narrow selector grammar, no cross-reference
checks between kinds, links for only some references (not Role `limits` keys or
`grantedKeys`), and an Alias that Core's admin apply batch rejects.

Apply (section 4.11) is testing-only: no remote deletion, no rollback, no
drift detection, and its batch fallback rests on a preview Core endpoint.

### 11.2 Behaviour documented in specs

Selection, layering and merge semantics, document envelopes, output naming and
pruning, and the per-kind rules have openspec specs (`resource-selection`,
`resource-layering`, `resource-documents`, `resolved-output`, `resource-kinds`).
Version pinning and YAML parity are still pinned only by tests, code comments
and the README.

### 11.3 Technical debt

- **Unused setting.** `resolver.repo` has a default in `DEFAULTS` but is never
  read.
- **Loose schemas.** Objects are not closed, so a misspelled property is not
  reported (the catalog's hand-written `schema/model-schema.json` did close
  `spec`). A Group's `spec` is not checked. The `validate` default is `warn`.
- **Hard-coded version.** `__version__` in `resolve.py` is `0.1.0` and must be
  bumped by hand in the commit that cuts a release, or a consumer pin to the
  release tag fails the pin check.
  `check_pinned_version` still accepts and strips a `v` prefix and prints
  `v<version>` in its error.
- **Dockerfile.**
  - It installs `git` "for convenience", although nothing uses it and the
    fetch-remote-catalog design intended to drop it.
  - It runs as root.
- **Link cycle check is untested against real fields.** No reference field can
  form a cycle today, so `check_no_cycles` is covered by tests that inject a
  field. A role `grantedKeys` link, if added, would create a Role/Key cycle
  with a key's `roles`.
- **Catalog re-parsed per run.** Each run (one per config file) parses every
  catalog file, and several environments mean several runs, each fetching the
  catalog again. This is cheap at today's catalog size.

### 11.4 Future directions

- Derive `__version__` from release tags so the pin check and the tags cannot
  disagree, and drop the `v` handling.
- Document CI/CD after the GitHub migration.
- Switch the `validate` default to `error` once the catalog and consumers are
  clean, and consider a warning-only report of unknown properties.
- Schemas for the remaining Core kinds, and a per-kind check of Group `spec`.
- Cross-reference checks between kinds (a role's `limits` keys, a model's
  `userRoles`), now that every kind is a registry entry.
- Singleton Core settings and `orgUnitRoles` as kinds.
- Remote deletion and drift detection for apply, and a merged Core config
  output.
- Provider resources for Application, ToolSet, Interceptor and Translator,
  which would give those kinds a Terraform output.
- More kinds as registry entries.
