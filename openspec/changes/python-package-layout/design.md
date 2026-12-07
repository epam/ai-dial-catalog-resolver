# Design

## Context

See proposal.md for motivation. Today: flat modules at the repo root (`resolve`, `apply`, `catalog_source`, `kinds`, `schemas`, `terraform`, `yamlcore`) import each other as top-level modules; `schemas.py` finds data at `Path(__file__).parent / "schemas"`; `resolve.py` re-execs into `.venv` when `ruamel` is missing; the Dockerfile copies the files and runs `python /app/resolve.py`; tests insert the repo root into `sys.path`; `core-integration.yml` runs `python resolve.py`. Poetry is the build backend with `package-mode = false`. CI and the shared release workflow only use `pyproject.toml`'s version.

## Goals / Non-Goals

**Goals:**
- A buildable, installable package with one version literal.
- Docker and CI keep working with the same user-facing behavior.

**Non-Goals:**
- Publishing, a publish workflow, or changing the build backend.
- A supported importable API beyond `main()` and `__version__`.
- Widening the Python range, or shipping a compatibility shim for `python resolve.py`.

## Decisions

- **`src/` layout, package `ai_dial_catalog_resolver`.** Prevents tests from importing the source tree by accident, so tests exercise the installed project. Alternative: flat package dir at the root: rejected, since the `src/` layout is the safer default for a library that will be built.
- **Move with `git mv`, rewrite imports to relative form** (`from . import kinds`). Alternative: absolute imports: more verbose, same effect. A `__main__.py` calls `main()`; `[project.scripts]` points at `ai_dial_catalog_resolver.resolve:main`.
- **Delete `_ensure_dependencies`.** Installed packages get dependencies from pip; the hook only served `python resolve.py`.
- **Version from `importlib.metadata.version("ai-dial-catalog-resolver")`**, catching `PackageNotFoundError` and returning `0+unknown`. Alternatives: generated `_version.py` or a dynamic-versioning plugin: rejected, they add a build step or a plugin for no gain when the release tooling already edits `pyproject.toml`. The unknown value can never equal a real tag, so the pin check fails loudly with no extra code.
- **Schemas as package data** at `src/ai_dial_catalog_resolver/schemas/`. `schemas.SCHEMA_DIR` stays relative to its own file. `tools/gen_schemas.py` output path and `overlay/` input path updated; `overlay/` and `tools/` stay outside the package. The existing tests that check `schemas/meta.json` against the Core tag follow the new path.
- **Poetry config:** `package-mode = true`; `packages = [{include = "ai_dial_catalog_resolver", from = "src"}]`; sdist `include` for `tests/` and `exclude` for `dial-core`, `openspec`, `docs`, `.devcontainer`. Poetry already adds README, LICENSE and `pyproject.toml` to the sdist. The exact keys are verified by the artifact test rather than assumed.
- **Docker:** the builder runs `poetry install --only main` with the sources copied in (installs the project into `/app/.venv` as an editable-style install; if Poetry installs editable, use `poetry build` + `pip install` of the wheel instead, to keep the final stage free of `src/`). `ENTRYPOINT ["ai-dial-catalog-resolver"]`. `tests/test_image.py` is rewritten to check the install and entrypoint instead of the `COPY` list.
- **Tests and dev:** drop every `sys.path.insert`; `make install` runs `poetry install` (with the project). `tests/check_parity.py` imports from the package.
- **Artifact test:** builds with `poetry build` into a temp dir, then inspects wheel and sdist file lists, entry points and metadata, and runs `--print-schema role` from a clean venv-free zip import check where practical. `make dist` runs the build plus a metadata validation (`twine check --strict`, installed into a throwaway venv rather than added to `poetry.lock`, because its docutils dependency fails the ORT license scan).
- **PUBLISHING.md** documents the future flow (tag, build, TestPyPI, PyPI via Trusted Publishing/OIDC) as a plan, not enabled. No workflow file is added.

## Risks / Trade-offs

- [Consumers calling `python resolve.py` break] → pre-release 0.1.0 and Docker entrypoint unchanged; stated in the commit message and docs, no migration guide.
- [`importlib.metadata` is stale in an editable dev install after a version edit] → reinstall (`make install`); documented in DEVELOPMENT.md.
- [Release tooling might also read `__version__`] → verified during implementation by reading the shared workflow inputs; the repo has no other reference.
- [Docker image size or an editable install leaving `src/` dependency] → install from a built wheel in the builder stage; the test checks the final stage.
- [Large rename diff] → pure `git mv` plus import edits in the first commit; metadata, `make dist`, test and PUBLISHING.md land in the second.
