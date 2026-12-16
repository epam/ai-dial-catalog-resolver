# ai-dial-catalog-resolver

Resolves DIAL resource configuration for consumer repositories: takes a catalog
of base resource definitions (models, roles, catalog schemas, keys, routes and
the other DIAL Core kinds), applies a consumer's selection rules, group
fragments and overrides, and writes one resolved file per resource as JSON,
YAML or Terraform.

This is a standalone, versioned dependency. It holds no configuration of its
own — every path it touches is derived from the config file a consumer hands
it.

```text
models-catalog/            base model definitions + JSON Schemas   (shared)
consumer-repo/             one team's config, resources, groups    (per team)
ai-dial-catalog-resolver/   this repo — the resolver                (shared)
```

How the resolver is built and why: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Usage

Run it from the consumer repository, which supplies the config:

```bash
cd consumer-repo
ai-dial-catalog-resolver
ai-dial-catalog-resolver --config prod.yaml --format yaml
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

```text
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

The resolver ships as a container image (`epam/ai-dial-catalog-resolver`, on GHCR and Docker Hub) with no `git` needed inside. Mount the consumer repo, pass `CATALOG_TOKEN` and any `@{env.NAME}` variables with `-e NAME`, and run it. Examples, secrets handling and output ownership: [docs/DOCKER.md](docs/DOCKER.md).

## Catalog

`catalog.location` is a local directory, an HTTPS git repository or an HTTPS archive; `ref` pins a branch, tag or SHA and `tokenEnv` names the variable holding the access token (default `CATALOG_TOKEN`, GitLab job tokens included). With no `catalog` section the public `epam/ai-dial-resource-catalog` repository at `development` is used. Source kinds, authentication and layout: [docs/CATALOG.md](docs/CATALOG.md).

## Resource documents

Every resource is a document with `apiVersion`, `kind`, `name`, optional `metadata` (`bucket`, `path`) and a `spec`. A document's kind comes only from its `kind:` field. Catalog documents are selected per kind in `resources.<section>`, merged with group fragments and then with the consumer's own `resources/` layers. Placement, the supported kinds, selecting and layering: [docs/RESOURCE_DOCUMENTS.md](docs/RESOURCE_DOCUMENTS.md).

## Schemas and validation

The resolver ships JSON Schemas (draft 2020-12) for the authoring documents of every kind except the two schema kinds, and for the `Group` envelope. Print one with `ai-dial-catalog-resolver --print-schema model`; `validate: warn | error | off` (default `warn`) controls checking. Details, the schema list and how to regenerate them: [docs/SCHEMAS.md](docs/SCHEMAS.md).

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

`tf` and `tf.json` render the same attribute map through two emitters. The resource type is fixed per kind, `bucket` and `path` come from the document's [`metadata`](docs/RESOURCE_DOCUMENTS.md#placement-metadata), and `name` is never written. Naming rules, links between resources, prices, upstream authentication and the provider schema: [docs/TERRAFORM_OUTPUT.md](docs/TERRAFORM_OUTPUT.md).

## Applying to a DIAL Core (testing only)

For small, throwaway test environments the resolver can send what it resolved to a running DIAL Core (`apply.enabled: true` or `--apply`), with no Terraform. It is off by default and not meant for production. Configuration, ordering and limits: [docs/APPLY.md](docs/APPLY.md).

## Version pinning

A consumer can pin the resolver version with `resolver.ref`; the run fails if it differs from the installed `__version__`. Details: [docs/VERSION_PINNING.md](docs/VERSION_PINNING.md).

## Pipeline

One pass handles every kind: scan, select, layer, merge, check, expand references, link, render. Nothing is written until every document has resolved, and one config describes one environment. The stages in order: [docs/PIPELINE.md](docs/PIPELINE.md).

## Setup

`poetry install` (or `make install`) creates `.venv` and installs the package, so `poetry run ai-dial-catalog-resolver` works. `make lint` and `make test` are what CI runs. Local Core and the devcontainer: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). The package builds as a wheel and sdist (`make dist`) but is not published yet: [docs/PUBLISHING.md](docs/PUBLISHING.md).

## Tests

```bash
.venv/bin/python -m pytest tests/          # unit tests, no Core needed (make test adds coverage)
```

Fixtures, the yq parity check, the local DIAL Core integration tests and the opt-in test that resolves the public resource catalog (`pytest -m real_catalog`): [docs/TESTING.md](docs/TESTING.md).

## Verifying a consumer repo

A consumer's `resolved/` directory is generated output that is checked in, so CI can
assert it is current without this repo owning any consumer's data:

```bash
cd consumer-repo
for config in dev.yaml prod.yaml; do
  ai-dial-catalog-resolver --config "$config"
done
git diff --exit-code resolved/
```

A non-empty diff means someone changed a model, group or override without
re-resolving.

## References

Any string value in a resolved document may contain `@{env.NAME}` (environment) or `@{dotted.path}` (a field of the same document); both are expanded last, just before output. `@@{` writes a literal `@{`. Syntax, chaining and errors: [docs/REFERENCES.md](docs/REFERENCES.md).

## Known gaps

What the resolver deliberately does not do yet (no catalog cache, HTTPS git and archive sources only, partial validation, and others): [docs/KNOWN_GAPS.md](docs/KNOWN_GAPS.md).
