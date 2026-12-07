# Catalog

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
`@{env.NAME}` (same syntax and escaping as [References](../README.md#references)); an unset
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
