# Tests

```bash
.venv/bin/python -m pytest tests/          # ~830 tests, ~2 min (make test adds coverage)
```

| | |
| --- | --- |
| `tests/test_resolve.py` | unit tests for merge, selectors, templating, YAML semantics |
| `tests/test_kinds.py` | the kind registry, the Role checks and the reference registry |
| `tests/test_links.py` | links between resources: the name index, HCL and Terraform JSON output, literal fallback, the setting, cycles |
| `tests/test_router_package.py` | the Router and Package kinds: lint, placement, Terraform output, links |
| `tests/test_policy_kinds.py` | Policy, PolicyAssignment and GlobalSettings: the path rule, lint, Terraform output, links, apply order and the `Settings` batch name |
| `tests/test_resources.py` | documents, selection, layering, output and schema validation, through the CLI |
| `tests/test_schemas.py` | the generated schemas, the generator, and the pins that keep them in step with Core |
| `tests/test_image.py` | the Dockerfile builds and installs the package and runs the console script; dev-only directories stay out of the image |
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

## Testing against a local DIAL Core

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

A walkthrough of this use case is in [docs/LOCAL_CORE_TESTING.md](LOCAL_CORE_TESTING.md).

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
