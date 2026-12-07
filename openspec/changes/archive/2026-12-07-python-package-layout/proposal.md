# Proposal

## Why

The resolver is a set of flat top-level modules run as `python resolve.py`, so it cannot be built or published as a Python package: Poetry runs with `package-mode = false`, and installing `resolve`, `kinds`, `schemas` and `apply` as top-level modules would pollute every user's `site-packages`. The version is also written twice (`pyproject.toml` and `__version__` in `resolve.py`). The release tooling rewrites only `pyproject.toml`, so `__version__` goes stale and the `resolver.ref` pin check compares against the wrong value. We want the repo ready for a PyPI release without publishing now.

## What Changes

- Move the modules into a `src/ai_dial_catalog_resolver/` package with package-qualified imports; ship `schemas/*.json` as package data.
- Add the console script `ai-dial-catalog-resolver` and `python -m ai_dial_catalog_resolver`; the supported public surface is the console script, `main()` and `__version__`.
- **BREAKING**: remove the root `resolve.py` entry point, its `.venv` re-exec hook (`_ensure_dependencies`) and the `python resolve.py` workflow.
- Make `pyproject.toml` the only place the version is written; `__version__` is read from installed metadata and falls back to `0+unknown` when the package is not installed.
- Docker image installs the project itself; `ENTRYPOINT` becomes `ai-dial-catalog-resolver`.
- Tests import from the package (no `sys.path` edits); dev and CI install the project (`poetry install` without `--no-root`).
- Packaging readiness, with no publishing: full `[project]` metadata and URLs, `make dist`, a test that inspects the built wheel and sdist, and `docs/PUBLISHING.md` describing the future Trusted Publishing release.
- Update README, `docs/`, `AGENTS.md` and the OpenSpec specs for the new invocation (no migration guide).
- The only workflow edit is the `python resolve.py` call in `core-integration.yml`. No publish workflow is added.

## Capabilities

### New Capabilities

- `package-distribution`: the resolver's installable package: console script and module entry point, single-source version, and the contents of the built wheel and sdist.

### Modified Capabilities

- `docker-usage`: the image's entrypoint is the installed console script; the scenario text no longer names `resolve.py`.
- `run-configuration`: the `resolver.ref` pin is compared with the single-sourced version, and an unknown version never satisfies a pin.

## Impact

- Code: every module moves under `src/ai_dial_catalog_resolver/`; imports change; `schemas.py` data path and `tools/gen_schemas.py` output path change.
- Build: `pyproject.toml` (`package-mode`, scripts, metadata, include/exclude), `Makefile` (`install`, `dist`), `Dockerfile`, `tests/` imports, `tests/test_image.py`, `.github/workflows/core-integration.yml` (one command).
- Docs: README, `docs/*`, `AGENTS.md`, `openspec/specs/docker-usage`, new `docs/PUBLISHING.md`.
- Python stays `>=3.14,<3.15`; `poetry-core` stays the build backend; no new runtime dependencies.
