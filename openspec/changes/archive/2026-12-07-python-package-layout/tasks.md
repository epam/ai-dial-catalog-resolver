# Tasks

## 1. Package layout and version

- [x] 1.1 `git mv` the seven modules into `src/ai_dial_catalog_resolver/`, add `__init__.py` and `__main__.py`, switch internal imports to relative; verify `python -c "import ai_dial_catalog_resolver.resolve"` works
- [x] 1.2 Remove `_ensure_dependencies` and the `__name__ == "__main__"` re-exec path; verify `grep -rn "_ensure_dependencies\|\.venv/bin" src` finds nothing
- [x] 1.3 Move `schemas/` into the package; point `tools/gen_schemas.py` (output and overlay paths) at it; verify `tools/gen_schemas.py --core-version <meta.json version>` produces no diff
- [x] 1.4 Set `package-mode = true`, `packages`, `[project.scripts]` in `pyproject.toml`; verify `poetry install` then `ai-dial-catalog-resolver --version` and `python -m ai_dial_catalog_resolver --version` agree
- [x] 1.5 Read `__version__` from `importlib.metadata` with the `0+unknown` fallback; add tests for installed and not-installed cases and for the pin check with an unknown version; verify they pass
- [x] 1.6 Drop all `sys.path.insert` hacks in `tests/` and `tests/check_parity.py`, import from the package, make `make install` install the project; verify `make test` and `tests/check_parity.py` pass
- [x] 1.7 Rewrite the Dockerfile builder/final stages and entrypoint, rewrite `tests/test_image.py`; verify `make docker_build` and `docker run --rm ai-dial-catalog-resolver --version` work
- [x] 1.8 Update the `core-integration.yml` command to `ai-dial-catalog-resolver`; verify with a `grep` that no `resolve.py` call remains under `.github/`
- [x] 1.9 Update README, `docs/` (DOCKER, DEVELOPMENT, TESTING, VERSION_PINNING, ARCHITECTURE incl. tech debt and module links, SCHEMAS, APPLY, CATALOG), `AGENTS.md` layout/commands/versioning text, `Makefile` comments and the devcontainer if needed; verify `make lint` passes and `grep -rn "resolve.py" README.md docs AGENTS.md` only finds legitimate module references
- [x] 1.10 Apply the delta specs (`docker-usage` wording, `run-configuration` pin requirement); verify `openspec validate python-package-layout --strict` passes

## 2. Publish readiness (no publishing)

- [x] 2.1 Complete `[project]` metadata (authors, keywords, classifiers, URLs) and sdist include/exclude; verify with the artifact test below
- [x] 2.2 Add a `make dist` target (`poetry build` + `twine check --strict` from a throwaway venv, not poetry.lock: docutils fails the ORT license scan); verify `make dist` succeeds and produces both artifacts
- [x] 2.3 Add `tests/test_distribution.py` that builds wheel and sdist and asserts contents, schemas, console script and metadata per `package-distribution`; verify it passes and fails when a schema is removed
- [x] 2.4 Write `docs/PUBLISHING.md` (future Trusted Publishing flow, marked not enabled), link it from README and `docs/DEVELOPMENT.md`; verify `make lint-md` passes
- [x] 2.5 Verify end to end: `make lint`, `make test`, `make dist`, and install the built wheel into a fresh venv and run `ai-dial-catalog-resolver --print-schema role`

## Workflow follow-up

- Commit as two commits: `feat!: restructure into the ai_dial_catalog_resolver package` (group 1) and `build: prepare the package for PyPI publishing` (group 2). Nothing is committed or pushed until asked.
- Archive the change after review.
