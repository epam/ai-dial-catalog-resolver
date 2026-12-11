# Known gaps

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
  [Links between resources](TERRAFORM_OUTPUT.md#links-between-resources).
- **The provider schema is a file you publish.** `terraform.schema` removes the
  resolver release from keeping up with the provider, not the need to refresh
  the exported file. It is not used to validate the spec (required, computed
  or sensitive attributes, leaf types), and a URL is fetched anonymously.
- **`--format yaml` is not byte-identical to `yq -P`**, only semantically
  equal. Nothing currently depends on the exact bytes; the default is JSON.
- **An Alias cannot use Core's admin apply batch.** Core 0.50.1 answers
  `Unknown kind: Alias`, so `--apply` pushes aliases only through the
  per-resource `PUT`. A new kind is a registry entry in `kinds.py`; see
  [docs/ARCHITECTURE.md](ARCHITECTURE.md).
- **Plugin has no support.** Core 0.51.0 has a Plugin resource, but the provider
  (0.3.10) has no resource for it, and the schemas are valid only if both output
  paths accept them.
- **Router, Package, Policy, PolicyAssignment and GlobalSettings are preview APIs.**
  Core 0.51.0 marks their endpoints
  `x-preview` and the provider (0.3.10) says they may change, so a resolver
  release can follow with a breaking change. They need Core 0.51.0 or newer;
  against an older Core the apply fails with Core's own error.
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
