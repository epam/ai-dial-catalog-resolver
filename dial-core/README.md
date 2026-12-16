# Local DIAL Core

A disposable [DIAL Core](https://github.com/epam/ai-dial-core) (plus Valkey) for testing resolver output against a real API. Development only; it is not part of the Docker image and holds only a demo key. Images are pulled from GHCR (`ghcr.io/epam/ai-dial-core`, `ghcr.io/valkey-io/valkey`) to avoid Docker Hub rate limits on CI runners.

Core runs on the **host**, not in the devcontainer, which has no Docker. The
devcontainer only makes HTTP calls to it.

| | Host | Devcontainer |
|---|---|---|
| Start | `dial-core/core.sh up` | nothing to start; `dial-core/core.sh up` only waits for the host's Core |
| Stop | `dial-core/core.sh down` | no effect |
| URL | `http://localhost:8081` | `http://host.docker.internal:8081` (`dial-core/core.sh url` prints it) |
| Admin key | `df54b7f3-12ff-4749-9ec9-e001e9d12650` | same |

`up` recreates Core when the image tag in `docker-compose.yml` changed, so
moving to a new Core version is: edit the tag, run `dial-core/core.sh up` on the
host. It prints the running version and warns when it differs from the pin.
`CORE_PORT` changes the port and `CORE_BIND` the publish address. The default,
`0.0.0.0`, is what lets the devcontainer reach the host, and also exposes the
demo key to your network: firewall the port, or set `CORE_BIND=127.0.0.1` when
you only use Core from the host. `CORE_URL` points everything at another Core.

`host.docker.internal` is mapped by `runArgs` in `.devcontainer/devcontainer.json`,
which takes effect after the devcontainer is rebuilt once. Until then `core.sh`
falls back to the container's default gateway.

Seed data lives in `core/config.json` (roles `admin` and `default`, one admin key, a `rate` route); settings in `settings/`. Resources created through the API persist in `core-data/` (git-ignored). To reset, stop Core and empty `core-data/`.

## Applying resolver output

`post-create.sh` copies `.env.example` to `.env` and writes a `~/.terraformrc` if none exists. Then:

```bash
source dial-core/.env
.venv/bin/python resolve.py -c <config> -f tf.json   # writes <kind>.<name>.tf.json
cd <output dir>                                 # needs a provider "aidial" block using
terraform init && terraform apply               # var.aidial_base_url / var.aidial_api_key
curl -H "Api-Key: $TF_VAR_aidial_api_key" "$TF_VAR_aidial_base_url/v1/models/<bucket>/<name>"
```

Without Terraform, the resolver can push its output itself (testing only; see
the README's "Applying to a DIAL Core"). Add to the config:

```yaml
apply:
  url: http://host.docker.internal:8081   # from the devcontainer
  apiKey: "@{env.CORE_API_KEY}"   # export CORE_API_KEY=df54b7f3-12ff-4749-9ec9-e001e9d12650
```

then run `.venv/bin/python resolve.py -c <config> --apply` (`--dry-run` prints
the plan). Core allows only the `platform` bucket. `DIAL_CORE_TEST_APPLY=1
pytest tests/test_apply_contract.py` pushes to this Core and reads it back.

## CI Core (`ci/`)

`ci/` is for the `integration-jwt` job in `.github/workflows/core-integration.yml`, not for local use: a Core
image with JWT verification **on** (the devcontainer Core above skips it), started
by `ci/start-core.sh` with plain `docker` commands. `prepare.sh` renders
`settings.json.template` from `GITHUB_REPOSITORY_PATH` and `AUDIENCE` (Core trusts GitHub Actions OIDC tokens, and only this repository's get admin rights),
and `check.sh` reads the applied resources back and checks that a missing and a
wrong-audience token are rejected with 401. Rendered output goes to `ci/rendered/`
(git-ignored).
