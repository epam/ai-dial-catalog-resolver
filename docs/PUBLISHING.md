# Publishing to PyPI

The package is ready to be published, but **publishing is not enabled**: there
is no publish workflow and no PyPI project configuration yet. This page records
the plan so that turning it on is a small, reviewed change.

## What is ready

- `pyproject.toml` carries the metadata PyPI needs (license, authors, keywords,
  classifiers, project URLs) and the `ai-dial-catalog-resolver` console script.
  `version` there is the only place the version is written.
- `make dist` builds the wheel and the sdist into `dist/` and runs
  `twine check --strict` on both. Nothing is uploaded.
- `tests/test_distribution.py` builds both artifacts and checks their contents:
  the wheel holds only the package and every schema, the sdist adds the README,
  LICENSE, `pyproject.toml` and the tests, and neither holds `dial-core/`,
  `openspec/`, `docs/` or `.devcontainer/`.

## Planned release flow

1. Cut the release as described in [VERSION_PINNING.md](VERSION_PINNING.md):
   `version` in `pyproject.toml` equals the `<major>.<minor>.<patch>` tag.
2. A release job builds with `poetry build`, runs `twine check --strict`, and
   uploads the same files it checked.
3. The upload uses PyPI
   [Trusted Publishing](https://docs.pypi.org/trusted-publishers/) (OIDC): the
   job gets a short-lived token from PyPI, so no API token is stored in the
   repository or in GitHub secrets. It needs `id-token: write` on that job only.
4. A dry run goes to TestPyPI first, with a separate trusted publisher entry.

## To switch it on later

- Register the project on PyPI and TestPyPI and add a trusted publisher that
  names this repository, the workflow file and an environment (for example
  `pypi`, with required reviewers).
- Add the release job to the shared release workflow setup, with that
  environment.
- Check that the name `ai-dial-catalog-resolver` is still free on PyPI.
- Decide the Python range: it is `>=3.14,<3.16`. 3.14 is the primary version
  (CI, the Docker image, release builds); 3.15 runs the test suite in CI.

## Try the artifacts locally

```bash
make dist
python -m venv /tmp/check && /tmp/check/bin/pip install dist/*.whl
/tmp/check/bin/ai-dial-catalog-resolver --version
```
