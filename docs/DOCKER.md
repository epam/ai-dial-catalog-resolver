# Running with Docker

The intended way to run the resolver on a local machine is the Docker image:
nothing to install, and the host only supplies the consumer repo and a place for
the output. The *project root* (see above) is what gets mounted: it holds the
config file, `resources/`, `groups/` and the rest of the consumer layout.

Published images (multi-arch, `linux/amd64` and `linux/arm64`) are available from
both registries; the `development` tag follows the `development` branch:

```bash
docker pull ghcr.io/epam/ai-dial-catalog-resolver:development
docker pull docker.io/epam/ai-dial-catalog-resolver:development
```

To build it yourself instead:

```bash
docker build -t ai-dial-catalog-resolver .

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/consumer-repo:/data/consumer-repo:ro" \
  -v "$PWD/out:/output" \
  -e OUTPUT_DIR=/output \
  -w /data/consumer-repo \
  ai-dial-catalog-resolver --config dev.yaml
```

- **Consumer directory.** Mount the consumer repo (the project root, which
  holds the config file, `resources/` and `groups/`) to `/data/consumer-repo` and make it
  the working directory. Paths in the config resolve against it, as they do
  anywhere else; `:ro` is enough because nothing is written there as long as
  `output.path` points elsewhere. `--config` is relative to the working
  directory (`-w`), not to the mount.
- **Output directory.** The resolver writes to the config's `output.path`, so
  point that at the mounted directory. The portable form reads it from the
  environment, so the same config also works when run directly (set
  `OUTPUT_DIR` to any local path):

  ```yaml
  output:
    path: "@{env.OUTPUT_DIR}"
  ```

  A fixed absolute path (`path: /output/dev/`) works too and needs no `-e`.
  Output written anywhere that is not a mounted directory stays inside the
  container and is lost when it exits. Give each environment's config its own
  output directory.
- **File ownership.** The image runs as root by default, so without `--user`
  the generated files on a Linux host are owned by root.
- **Arguments.** Everything after the image name is a resolver flag (`--config`,
  `--format`, `--version`; see above).

**Passing secrets.** The container sees only the variables you pass. Anything
the config, groups or resources reference as `@{env.NAME}` (for example
`key: "@{env.OPENAI_API_KEY}"` in a group fragment) has to be forwarded, and so
does `CATALOG_TOKEN`. Write the name without a value and Docker takes it from
your shell, so the secret never appears in the command line or shell history:

```bash
export OPENAI_API_KEY=sk-xxxxxxxx
export CATALOG_TOKEN=ghp_xxxxxxxx

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/consumer-repo:/data/consumer-repo:ro" \
  -v "$PWD/out:/output" \
  -e OUTPUT_DIR=/output \
  -e OPENAI_API_KEY \
  -e CATALOG_TOKEN \
  -w /data/consumer-repo \
  ai-dial-catalog-resolver --config dev.yaml
```

For several variables, keep them in a file outside the repo and use
`--env-file ~/.config/dial/secrets.env` (`NAME=value` lines) instead of one
`-e` each. A variable that is referenced but not passed stops the run with an
error that names it. The value is written into the resolved files wherever it
is referenced, so do not commit that output; for values that should stay out of
files, leave a Terraform reference such as `"${var.openai_key}"` in the source,
which passes through untouched (see [References](../README.md#references)).

**Local catalog.** To use a catalog from the host instead of fetching one,
mount it and point `catalog.location` at the mounted path, here a sibling of the
consumer repo (`location: ../models-catalog`, relative to the project root):

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/consumer-repo:/data/consumer-repo:ro" \
  -v "$PWD/models-catalog:/data/models-catalog:ro" \
  -v "$PWD/out:/output" \
  -e OUTPUT_DIR=/output \
  -w /data/consumer-repo \
  ai-dial-catalog-resolver --config dev.yaml
```

No network access happens for a local catalog, so `CATALOG_TOKEN` is not
needed.
