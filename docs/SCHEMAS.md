# Schemas and validation

The resolver ships JSON Schemas (draft 2020-12) for the authoring documents of
`Model`, `Role`, `Key`, `Route`, `Application`, `ToolSet`, `Interceptor`,
`Translator`, `Alias`, `Router`, `Package`, `Policy`, `PolicyAssignment` and `GlobalSettings`, and
for the `Group` envelope. Print one with
`ai-dial-catalog-resolver --print-schema model`, for example to point an editor at it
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
  `target` (with a `path`) for an Alias, `deployments` for a Package, `kind`, `quantity`, `per`, `object` and `cost` for a
  Policy, and `policy` for a PolicyAssignment. An Application, a ToolSet, a Router and
  GlobalSettings require nothing in `spec`.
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

## Regenerating the schemas

**The schemas are valid only if both output paths accept them.** The same
authored document is written as bare Core JSON/YAML (checked against Core's API,
the pinned Core version) and as Terraform (checked against the `epam/aidial`
provider schema, `terraform.PROVIDER_VERSION`). A property the schema allows but
only one side supports breaks the other output, so when you regenerate the
schemas or bump either version, confirm that Core and the provider both handle
every property the schemas permit, remembering that Terraform names parameters in
snake_case (`baseUrl` is `base_url`) while Core and the schemas use camelCase (the Core integration tests and the provider
fixture tests cover the two sides).

The schemas in `src/ai_dial_catalog_resolver/schemas/` (shipped as package data) are generated from one pinned DIAL Core release
(`schemas/meta.json`, which equals the Core version in `dial-core/`) and
`overlay/overlay.json`, which corrects Core's OpenAPI where it does not match
authoring documents (for example prices are strings and `unlimited` is a valid
limit) and lists each kind's required properties with the reason. A kind's overlay
`properties` add ones the OpenAPI lacks (Application's camelCase `externalServices`
and `allowUserExternalServices`; the OpenAPI has only the snake_case spellings,
which Core also accepts). To move to a
new Core release:

```bash
.venv/bin/python tools/gen_schemas.py --core-version 0.51.0
```

The command fetches that release's `docs/open_api_core.yaml` (cached in
`tests/.cache/`), rewrites `schemas/*.json` and `schemas/meta.json`, and lists the
properties added, removed and changed; review that list. Update the Core image
tag in `dial-core/docker-compose.yml` to match (a test enforces it), then run the
tests, including the Core integration tests, which check the required
properties against the running Core. A test regenerates the schemas and fails if
the committed files differ.
