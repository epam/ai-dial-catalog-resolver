# Testing resolver output against a local DIAL Core

Use case: you changed the resolver (or the catalog, or a consumer's config) and want proof that the
generated Terraform really applies to a DIAL Core, round-trips through its REST API and leaves
nothing behind. The unit suite cannot show that, because it never talks to Core.

For the full list of settings see "Testing against a local DIAL Core" in the [README](../README.md).
This page is the walkthrough.

## What the test does

`tests/test_core_integration.py` takes a *consumer project* (a directory with `config.yaml`) and:

1. copies it to a scratch directory, so the working tree is never touched;
2. resolves it as `tf.json` and as `tf`, and applies each to the local Core with the `epam/aidial` provider;
3. reads every applied resource back over Core's REST API (paths checked against the OpenAPI
   document of the running Core version);
4. plans a second time, which must be empty (the output round-trips through Core);
5. destroys what it created, then checks both formats produced the same state;
6. resolves `json` and `yaml` and checks they carry the same documents.

It is opt-in: without `DIAL_CORE_TEST_DIR` the whole module is skipped.

## Prerequisites

| Need | Notes |
| --- | --- |
| Local Core | Started on the host with `dial-core/core.sh up`; the devcontainer reaches it as `http://host.docker.internal:8081` (the default of these tests; from the host set `DIAL_CORE_TEST_URL=http://localhost:8081`). See [dial-core/README.md](../dial-core/README.md). |
| `terraform` | On `PATH`; the provider is downloaded on first run. |
| `CATALOG_TOKEN` | Only for a private catalog. The token is read from the environment and never written anywhere. |

Check Core is up: `dial-core/core.sh up` (inside the devcontainer it only waits for the host's Core), or `curl $(dial-core/core.sh url)/health` answers `200`.

## Running

```bash
# baseline: two catalog models plus standalone resources
DIAL_CORE_TEST_CATALOG=$PWD/tests/fixtures/catalog \
DIAL_CORE_TEST_DIR=tests/consumers/local-core \
  .venv/bin/python -m pytest tests/test_core_integration.py -v

# selection and layering features
DIAL_CORE_TEST_CATALOG=$PWD/tests/fixtures/catalog \
DIAL_CORE_TEST_DIR=tests/consumers/selected \
  .venv/bin/python -m pytest tests/test_core_integration.py -v
```

Seven tests run per consumer, about 15-30 seconds. `terraform destroy` runs even after a failed apply,
so Core is left clean; if a run is killed, empty `dial-core/core-data/` to reset it.

## The consumers

Both live in `tests/consumers/`. They leave `catalog` at the resolver default and CI points them at the
synthetic catalog in `tests/fixtures/catalog` with `DIAL_CORE_TEST_CATALOG=$PWD/tests/fixtures/catalog`; use
the same variable locally (see "Trying another catalog or ref").

| Consumer | Purpose | Resolves to |
| --- | --- | --- |
| `local-core` | Baseline. Two catalog models by `names`; standalone role, key, route, application, toolset, interceptor, translator, alias, router, package, policy, policy assignment and global settings. | 2 models, 1 role, 1 key, 1 route, 1 application, 1 toolset, 1 interceptor, 1 translator, 1 alias, 1 router, 1 package, 1 policy, 1 policy assignment, 1 global settings |
| `selected` | Selection and layering: selectors with `&&`, `\|\|`, `!=`; `names`; `exclude`; a group adding upstreams; an override (including a `null` deleting a key); standalone model, roles, keys, routes and catalog schema. | 4 models, 2 roles, 2 keys, 2 routes, 1 catalog schema |

The json/yaml-only kinds (Application, ToolSet, Interceptor, Translator, ApplicationTypeSchema) cannot be
rendered as Terraform, so a consumer used with this test cannot contain them. They are covered by the unit suite.

## Trying another catalog or ref

The catalog settings can be overridden without editing a consumer; they are written into the scratch copy:

```bash
DIAL_CORE_TEST_DIR=tests/consumers/selected \
DIAL_CORE_TEST_CATALOG=../models-catalog \     # a local directory, a git URL or an archive
DIAL_CORE_TEST_CATALOG_REF=my-branch \
  .venv/bin/python -m pytest tests/test_core_integration.py -v
```

The other overrides (`..._CATALOG_PATH`, `..._CATALOG_TOKEN_ENV`, `DIAL_CORE_TEST_VERSION`,
`DIAL_CORE_TEST_API_KEY`, `DIAL_CORE_TEST_OPENAPI`) are in the README table.

## Writing a consumer that applies cleanly

A consumer for this test is an ordinary consumer config with these extra constraints, all learned from
real failures:

- **Bucket `platform`.** Core allows no other; it is the default `metadata.bucket` for these kinds.
- **No Terraform variables.** Only `aidial_base_url` and `aidial_api_key` are declared, so `${var.x}` in a
  resource fails with "undeclared input variable". Use literal values.
- **No unset secrets.** `@{env.X}` / `${env.X}` the environment lacks is a hard error; narrow `include`
  to the models whose secrets you have.
- **`groups/` must exist** when `groupsPath` is used (default `groups/`), even if empty.
- **Provider schema rules:** every `upstreams` entry needs `weight` and `tier`; a role's `costLimit`
  values must be numbers (`unlimited` is rejected); one document per YAML file.
- **Relative `catalog.location`** must stay inside the project, because the project is copied.
- Put `output.path` somewhere under the project; `tests/consumers/*/resolved/` is git-ignored.

To reproduce a failure by hand, resolve with the same config and apply it with the provider block from
`dial-core/README.md` ("Applying resolver output").

## Reading failures

| Symptom | Likely cause |
| --- | --- |
| All tests skipped | `DIAL_CORE_TEST_DIR` not set. |
| `env var $X ... is not set` | The consumer references a secret you have not exported. |
| `... (catalog.tokenEnv) is not set` / HTTP 401 | `CATALOG_TOKEN` missing or expired. |
| `not a resource document` for a catalog file | `catalog.path` too wide; set it to the directory holding the models. |
| `terraform apply` error about an attribute type | The resolved resource does not match the provider schema; see the rules above. |
| `test_second_plan_is_empty` fails | Output does not round-trip through Core: a real resolver or renderer bug. |
| `test_formats_apply_identically` fails | `tf` and `tf.json` disagree on a value. Encoding differences in JSON-string fields (role `limits`, catalog `schema`) are ignored on purpose; anything else is a renderer bug. |
