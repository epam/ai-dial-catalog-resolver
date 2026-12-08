FROM python:3.14-slim

ARG YQ_VERSION=v4.44.6
ARG GITLEAKS_VERSION=8.21.2
ARG GH_VERSION=2.106.1
ARG POETRY_VERSION=2.5.2
ARG TERRAFORM_VERSION=1.17.0

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    jq \
    make \
    gnupg \
    unzip \
    sudo \
    less \
    libatomic1 \
    && rm -rf /var/lib/apt/lists/*

# Node (for Claude Code), copied from the official image
COPY --from=node:26-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:26-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

ARG MARKDOWNLINT_CLI2_VERSION=0.24.2

RUN npm install -g @anthropic-ai/claude-code @fission-ai/openspec "markdownlint-cli2@${MARKDOWNLINT_CLI2_VERSION}"

RUN useradd -m -s /bin/bash -u 1000 node \
    && echo "node ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/node

# yq (needed by tests/check_parity.py)
RUN curl -fsSL -o /usr/local/bin/yq "https://github.com/mikefarah/yq/releases/download/${YQ_VERSION}/yq_linux_amd64" \
    && chmod +x /usr/local/bin/yq

# gitleaks
RUN curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" | tar -xz -C /usr/local/bin gitleaks

# GitHub CLI (push over HTTPS and CI status via GH_TOKEN)
RUN curl -fsSL "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_amd64.tar.gz" | tar -xz --strip-components=2 -C /usr/local/bin "gh_${GH_VERSION}_linux_amd64/bin/gh"

# Poetry manages the project's virtual environment (.venv in the project)
RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}"
ENV POETRY_VIRTUALENVS_IN_PROJECT=true

# terraform (needed by tests/refresh_provider_schema.sh)
RUN curl -fsSL -o /tmp/terraform.zip "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/terraform_${TERRAFORM_VERSION}_linux_amd64.zip" \
    && unzip -q /tmp/terraform.zip terraform -d /usr/local/bin \
    && rm /tmp/terraform.zip

USER node
WORKDIR /workspaces
