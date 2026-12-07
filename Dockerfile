# ai-dial-catalog-resolver is a standalone, versioned dependency. It is invoked
# from a consumer repo, whose config's `catalog` section says where the models
# catalog lives: by default the public epam/ai-dial-resource-catalog repository, fetched over
# HTTPS (a private catalog takes a token in $CATALOG_TOKEN). The git executable is installed in the image for
# convenience, but catalog fetching doesn't depend on it: git is spoken by a
# pure-Python library.
#
#   docker build -t ai-dial-catalog-resolver .
#   docker run --rm \
#     -e CATALOG_TOKEN \
#     -v "/path/to/consumer-repo:/data/consumer-repo" \
#     -w /data/consumer-repo \
#     ai-dial-catalog-resolver --config config.yaml
#
# A local catalog (`catalog.location: ../models-catalog`) is mounted as a
# sibling of the consumer repo instead:
#
#   -v "/path/to/models-catalog:/data/models-catalog"
#
ARG PYTHON_IMAGE=python:3.14-alpine
ARG POETRY_VERSION=2.5.2

# Build stage: Poetry resolves the locked runtime dependencies into /app/.venv.
FROM ${PYTHON_IMAGE} AS builder
ARG POETRY_VERSION
ENV POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1
WORKDIR /app
RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}"
# Install dependencies first so they're cached independently of source changes.
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root
# Then build the project into a wheel and install it (with its schemas) into the
# same venv, so the final image runs the installed `ai-dial-catalog-resolver`.
COPY README.md LICENSE ./
COPY src/ ./src/
RUN poetry build --format wheel \
    && pip --python /app/.venv/bin/python install --no-cache-dir --no-deps dist/*.whl
# The venv seeds its own pip, which vendors pkg_resources (setuptools 70.3.0,
# CVE-2025-47273). It is a build tool only, so drop it before the venv is copied.
RUN rm -rf /app/.venv/lib/python3.14/site-packages/pip* \
           /app/.venv/bin/pip*

FROM ${PYTHON_IMAGE}

WORKDIR /app

# `apk upgrade` pulls in OS security fixes (busybox, openssl) that are released
# after the base image was built, so Trivy doesn't flag them.
RUN apk upgrade --no-cache && apk add --no-cache git

# pip and setuptools are build tools only. They bundle their own copies of
# urllib3, msgpack etc., which Trivy flags, so drop them from the final image.
RUN pip uninstall -y pip setuptools \
    && rm -rf /usr/local/lib/python3.14/site-packages/pip* \
              /usr/local/lib/python3.14/site-packages/setuptools* \
              /usr/local/lib/python3.14/site-packages/pkg_resources \
              /usr/local/lib/python3.14/ensurepip

COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"

# The run's actual working directory is whatever the caller mounts/passes via
# `-w`; this is just a sane default for the simple case of mounting a single
# consumer repo with no catalog path to resolve outside it.
WORKDIR /workspace

ENTRYPOINT ["ai-dial-catalog-resolver"]
