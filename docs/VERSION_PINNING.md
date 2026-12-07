# Version pinning

A consumer opts into version pinning, mirroring how it pins the catalog:

```yaml
resolver:
  ref: 0.1.0
```

The resolver refuses to run when its own version doesn't match, before writing
anything:

```text
Error: config pins resolver 0.2.0, but this is ai-dial-catalog-resolver v0.1.0
       check out 0.2.0 of the resolver, or update resolver.ref in the config
```

`ref` must be a release tag. Pinning exists to make a run reproducible, so a
branch or a bare SHA cannot satisfy it and is rejected the same way a wrong
version is. Unpinned is the default: with no `resolver.ref` the check is
skipped, which is also the supported way to develop against a working copy.

Releases follow the DIAL
[branching strategy](https://github.com/epam/ai-dial/blob/main/CONTRIBUTING.md#branching-strategy):
`development` is the single upstream branch, each supported release has a
`release-<major>.<minor>` branch, and each release is tagged
`<major>.<minor>.<patch>` with no `v` prefix (a leading `v` in `resolver.ref`
is still ignored). Patches land on `development` first and are cherry-picked
into the release branch. The pin check compares against the installed package version, which comes from
`version` in `pyproject.toml` (the only place it is written), so it must match
the tag a release is cut from. The first public release is `0.1.0`. A resolver
that is not installed reports `0+unknown`, which never satisfies a pin.
