IMAGE_NAME ?= ai-dial-catalog-resolver
PLATFORM ?= linux/amd64
POETRY ?= poetry
POETRY_PYTHON ?= python
DOCKER ?= docker
ARGS ?=
# Use the installed markdownlint-cli2 (the devcontainer has it), else fetch the pinned version
MARKDOWNLINT ?= $(or $(shell command -v markdownlint-cli2 2>/dev/null),npx --yes markdownlint-cli2@0.24.2)

# Any non-empty CI value (even 'false' or '0') means that CI is enabled
CI ?=

.PHONY: all init_env install build dist lint lint-md format test docker_build docker_run clean

all: build

init_env:
	$(if $(CI),,$(POETRY) env use $(POETRY_PYTHON))

install: init_env
	$(POETRY) install

# "build" installs the package and builds the image.
build: install docker_build

# Build the wheel and sdist into dist/ and validate their metadata (nothing is published).
# twine runs from a throwaway venv, not from poetry.lock: it pulls in docutils, which
# the license scan (ORT) flags, and it is only a build-time check.
TWINE_VENV ?= .twine-venv

dist: install
	rm -rf dist
	$(POETRY) build
	python3 -m venv $(TWINE_VENV)
	$(TWINE_VENV)/bin/pip install --quiet twine
	$(TWINE_VENV)/bin/twine check --strict dist/*

lint: install
	$(POETRY) run ruff check .
	$(POETRY) run ruff format --check .
	$(MAKE) lint-md

# Markdown: README.md, AGENTS.md and docs/ (rules in .markdownlint-cli2.yaml)
lint-md:
	$(MARKDOWNLINT)

format: install
	$(POETRY) run ruff check --fix .
	$(POETRY) run ruff format .
	$(MARKDOWNLINT) --fix

# Core integration tests need a running Core: see dial-core/README.md and
# docs/LOCAL_CORE_TESTING.md (they are skipped unless DIAL_CORE_TEST_DIR is set).
test: install
	$(POETRY) run pytest --cov=. --cov-report=term --cov-report=xml:coverage.xml $(ARGS)

docker_build:
	$(DOCKER) build --platform $(PLATFORM) -t $(IMAGE_NAME):dev .

docker_run: docker_build
	$(DOCKER) run --rm $(IMAGE_NAME):dev --help

clean:
	$(POETRY) env remove --all
	rm -rf .pytest_cache .ruff_cache coverage.xml dist .twine-venv
