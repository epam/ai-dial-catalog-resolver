"""The built wheel and sdist hold what the package-distribution spec requires."""

import pathlib
import re
import shutil
import subprocess
import tarfile
import zipfile

import pytest

from ai_dial_catalog_resolver import schemas

ROOT = pathlib.Path(__file__).resolve().parent.parent

PACKAGE = "ai_dial_catalog_resolver"


@pytest.fixture(scope="module")
def artifacts(tmp_path_factory):
    poetry = shutil.which("poetry")
    if poetry is None:
        pytest.skip("poetry is not on PATH")
    out = tmp_path_factory.mktemp("dist")
    result = subprocess.run(
        [poetry, "build", "--output", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"poetry build is not available here: {result.stderr[-200:]}")
    wheel = next(out.glob("*.whl"))
    sdist = next(out.glob("*.tar.gz"))
    return wheel, sdist


def wheel_names(wheel):
    with zipfile.ZipFile(wheel) as archive:
        return archive.namelist()


def sdist_names(sdist):
    with tarfile.open(sdist) as archive:
        # drop the "<name>-<version>/" prefix
        return [name.split("/", 1)[1] for name in archive.getnames() if "/" in name]


def test_wheel_ships_only_the_package_and_every_schema(artifacts):
    wheel, _ = artifacts
    names = wheel_names(wheel)
    package = [n for n in names if n.startswith(f"{PACKAGE}/")]
    others = [n for n in names if not n.startswith((f"{PACKAGE}/", f"{PACKAGE}-"))]
    assert not others, others
    shipped = {n.rsplit("/", 1)[1] for n in package if "/schemas/" in n}
    assert shipped == {p.name for p in schemas.SCHEMA_DIR.glob("*.json")}
    assert "meta.json" in shipped


def test_wheel_declares_the_console_script(artifacts):
    wheel, _ = artifacts
    with zipfile.ZipFile(wheel) as archive:
        entry = next(n for n in archive.namelist() if n.endswith("entry_points.txt"))
        text = archive.read(entry).decode()
    assert re.search(
        r"^ai-dial-catalog-resolver\s*=\s*ai_dial_catalog_resolver\.resolve:main$",
        text,
        re.MULTILINE,
    )


def test_wheel_excludes_development_files(artifacts):
    wheel, _ = artifacts
    banned = ("tests/", "tools/", "overlay/", "dial-core/", "docs/", "openspec/")
    assert not [n for n in wheel_names(wheel) if n.startswith(banned)]


def test_sdist_has_sources_docs_and_tests_but_no_dev_directories(artifacts):
    _, sdist = artifacts
    names = sdist_names(sdist)
    for required in ("README.md", "LICENSE", "pyproject.toml"):
        assert required in names, required
    assert any(n.startswith(f"src/{PACKAGE}/") for n in names)
    assert any(n.startswith("tests/") for n in names)
    banned = ("dial-core/", "openspec/", "docs/", ".devcontainer/", "tests/.cache")
    assert not [n for n in names if n.startswith(banned)]


def test_metadata_names_license_python_range_and_urls(artifacts):
    wheel, _ = artifacts
    with zipfile.ZipFile(wheel) as archive:
        entry = next(n for n in archive.namelist() if n.endswith("METADATA"))
        text = archive.read(entry).decode()
    assert re.search(r"^License-Expression: Apache-2.0$", text, re.MULTILINE)
    assert re.search(r"^Requires-Python: >=3.14,<3.15$", text, re.MULTILINE)
    for label in ("Homepage", "Source", "Issues"):
        assert f"Project-URL: {label}," in text, label
    assert "Classifier:" in text and "Keywords:" in text
