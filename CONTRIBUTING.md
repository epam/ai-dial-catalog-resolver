# How to contribute

As an open-source project in a rapidly developing field, we are open to contributions, whether it be in the form of a new feature, improved infrastructure, or better documentation.

For detailed information on how to contribute, see the full [contributing documentation](https://github.com/epam/ai-dial/blob/main/CONTRIBUTING.md).

## Development

The project uses [Poetry](https://python-poetry.org/) and Python 3.14.

```bash
make install   # poetry install
make lint      # ruff check and ruff format --check
make format    # ruff format
make test      # pytest with coverage
```

`development` is the single upstream branch: open pull requests against it. Pull request titles follow [Conventional Commits](https://www.conventionalcommits.org/) and are squash-merged. See [AGENTS.md](AGENTS.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the code is organized.
