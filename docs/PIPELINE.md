# Pipeline

One pass handles every kind:

```text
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

## One config per environment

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
