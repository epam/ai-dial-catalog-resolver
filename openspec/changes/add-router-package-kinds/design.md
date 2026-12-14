## Context

Both kinds are in Core's admin apply union and have PUT collections, and the provider has resources for both. Neither has a file-config `required` list in the OpenAPI, so `required` comes from the provider.

## Decisions

- **Registry entries only.** Each kind is a `Kind(...)` entry with `buckets=PLATFORM_BUCKETS`, no new hooks beyond `lint`. The generator already mirrors `Kind.buckets`.
- **Package is a link target** with `link_attribute="reference"` and values `[path]`; Router with `link_attribute="api_name"`, values `[name, path]`, like Model.
- **Alias** `target_path` gets a `routers` prefix reference.
- **Router `endpoint`** is not written by the provider (it uses `interfaces`); a `lint` message notes it, since Core answers 422.
- **Apply**: nothing new in `apply.py`; ordering comes from references. The hard-coded collection dicts in tests gain the two entries.

## Risks

- Both are preview APIs; documented in `docs/KNOWN_GAPS.md`.
- Provider export may show attributes the docs missed; the refreshed fixture (previous change) is authoritative.
