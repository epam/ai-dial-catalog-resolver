# Applying to a DIAL Core (testing only)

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
ai-dial-catalog-resolver --config dev.yaml --apply --dry-run   # print the plan, send nothing
ai-dial-catalog-resolver --config dev.yaml --apply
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
  Role, Key, Model, Route, the other kinds, then by name. A package comes before
  the policy that lists it and a policy before the assignments that name it. A reference cycle is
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
