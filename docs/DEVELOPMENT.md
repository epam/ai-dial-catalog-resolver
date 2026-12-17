# Setup

```bash
poetry install   # Poetry 2.x; installs the project too. make install does the same
```

With `POETRY_VIRTUALENVS_IN_PROJECT=true` (the devcontainer sets it) the environment is `.venv`.
The project is installed into it, so `.venv/bin/ai-dial-catalog-resolver` and
`.venv/bin/python -m ai_dial_catalog_resolver` run the sources in `src/`. The
version comes from the installed metadata, so run `poetry install` again after
editing `version` in `pyproject.toml`.

A devcontainer (`.devcontainer/`) provides Python 3.14, `yq`, `jq`, `ruff` and
Claude Code, and creates the venv on first start. A local DIAL Core to apply
resolver output against (`dial-core/`) runs on the host, started with
`dial-core/core.sh up`, and is reached from the devcontainer at
`http://host.docker.internal:8081`; see [dial-core/README.md](../dial-core/README.md).

Notes on the development environment:

- The devcontainer is a single container built from `.devcontainer/Dockerfile`
  (no compose). It expects `~/devcontainer.env` on the host (`GIT_USER_NAME`,
  `GIT_USER_EMAIL`, `GH_TOKEN`) and maps `host.docker.internal` to the host, so
  it can reach a Core started there.
- Rebuild from the host (needs `@devcontainers/cli`), then open a shell:

  ```bash
  devcontainer up --workspace-folder . --remove-existing-container --build-no-cache
  devcontainer exec --workspace-folder . bash
  ```

  In VS Code: **Dev Containers: Rebuild and Reopen in Container**. Drop
  `--build-no-cache` for a faster rebuild.
- Core runs on the host, not in the devcontainer. Start it **on the host** with
  `dial-core/core.sh up` and stop it with `dial-core/core.sh down`. Inside the
  devcontainer it is `http://host.docker.internal:8081` (`dial-core/core.sh url`
  prints it; `CORE_URL` overrides) and from the host `http://localhost:8081`.
- To change the Core version, set the new tag on `image: ghcr.io/epam/ai-dial-core:<version>`
  in `dial-core/docker-compose.yml` (and the version mentioned in
  `docs/ARCHITECTURE.md`), then run `dial-core/core.sh up` on the host. It recreates
  Core and warns if the running version differs from the pin; the devcontainer needs
  no rebuild. Core's state in `dial-core/core-data/` is kept, so empty it too if the
  new version needs a clean start. The integration test warns (`test_core_version`)
  until the running Core matches the pin.
- `source dial-core/.env` exports `TF_VAR_aidial_api_key`, `TF_VAR_aidial_base_url` and
  `TF_VAR_aidial_role_bucket` for `terraform apply` against the local Core. The key is a public demo key; never
  reuse it elsewhere.
- Reset Core's state by stopping it and emptying `dial-core/core-data/` (keep
  `.gitkeep`). The home volume `ai-dial-catalog-resolver-home` persists the venv,
  Terraform plugin cache and shell history across rebuilds.
- The unit tests (`pytest tests/`) never need Core or the network; the opt-in real-catalog test (`pytest -m real_catalog`, see [TESTING.md](TESTING.md)) needs the network.

Building the distributable package (`make dist`) and the plan for publishing it:
[PUBLISHING.md](PUBLISHING.md).
