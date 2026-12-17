"""Resolve the public epam/ai-dial-resource-catalog with its own `ci/resolve.yaml`.

Opt-in (`pytest -m real_catalog`): it needs the network, and the default suite
deselects it. The catalog's config is used unchanged (`validate: error`), so any
resource the schemas reject, any warning and any pipeline error fails the test.
There is no allowlist: a wrong or too strict schema is fixed in the resolver, any
other failure is a catalog defect.
"""

import os
import pathlib

import pytest

from ai_dial_catalog_resolver import catalog_source, resolve

REPOSITORY = "https://github.com/epam/ai-dial-resource-catalog.git"
REF = os.environ.get("REAL_CATALOG_REF") or "development"
FORMATS = ("json", "yaml", "tf.json", "tf")
# Output files are `<kind lower-cased>.<name>.<fmt>`.
KINDS = ("model", "application", "toolset", "applicationtypeschema")

pytestmark = pytest.mark.real_catalog


@pytest.fixture(scope="module")
def checkout(tmp_path_factory):
    """The whole repository (the config lives in `ci/`, outside `catalog/`)."""
    target = tmp_path_factory.mktemp("real-catalog")
    catalog_source.fetch_git(REPOSITORY, REF, None, target)
    return target


@pytest.fixture(scope="module")
def outputs():
    """Format -> sorted output file names, filled in by the parametrized test."""
    return {}


@pytest.mark.parametrize("fmt", FORMATS)
def test_catalog_resolves_cleanly(
    fmt, checkout, outputs, tmp_path, monkeypatch, capsys
):
    config = checkout / "ci/resolve.yaml"
    assert config.is_file(), f"{REPOSITORY}@{REF} has no ci/resolve.yaml"
    out = tmp_path / "out"
    monkeypatch.setenv("OUT_DIR", str(out))
    monkeypatch.chdir(checkout / "ci")

    code = resolve.main(["--config", str(config), "--format", fmt])

    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""

    names = sorted(p.name for p in pathlib.Path(out).iterdir() if p.is_file())
    suffix = f".{fmt}"
    files = [n for n in names if n.endswith(suffix)]
    for kind in KINDS:
        assert any(n.startswith(f"{kind}.") for n in files), (
            f"no {kind} output for format {fmt}"
        )
    outputs[fmt] = files


def test_every_format_writes_the_same_number_of_files(outputs):
    assert set(outputs) == set(FORMATS), "a format did not run"
    counts = {fmt: len(files) for fmt, files in outputs.items()}
    assert len(set(counts.values())) == 1, counts
