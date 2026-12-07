# References

Any string value in a resolved document, of any kind, may contain references, expanded
last, just before the file is written (all output formats). The config's
`resourcesPath` and `output.path` settings accept them too:

| Syntax | Meaning |
|---|---|
| `@{env.NAME}` | the process environment variable `NAME`; fatal if unset |
| `@{spec.displayName}` | another field of the same document, by dotted path, read from the final merged document |
| `@@{` | a literal `@{` |

Field references may chain and must end in a scalar; a missing target, a map or
list target, a cycle, or an unterminated/empty `@{` is an error. A string that
is exactly one reference keeps the target's type (`@{spec.maxTokens}` stays an
integer); otherwise the value is embedded as text. Environment values are never
re-scanned, and keys are not expanded.

The delimiter is deliberately not `${...}`, `{{...}}` or `%{...}`: those pass
through untouched so Terraform, Helm or shell placeholders can be left in the
output for a downstream tool. The `tf` renderer writes them unchanged, so
`key: "${var.ai_proxy_key}"` reaches Terraform as an interpolation, exactly as
in `tf.json`. To keep a literal `${` or `%{`, write Terraform's own escape,
`$${` or `%%{`, in the source.

`${env.VAR}` is not expanded by the resolver: it passes through literally. Use
`@{env.VAR}` in groups and resources.

Text such as `{env}`, `{name}` or `{spec.x}` (single braces) is never templated; it
passes through unchanged in model data, and in the path settings (`resourcesPath` and
`output.path`) it is an error that names the setting. `@{}` references are the only
templating.
