"""The Dockerfile installs the package, and the dev-only parts stay out of the image."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text()
PYPROJECT = (ROOT / "pyproject.toml").read_text()


def copy_sources():
    """The sources of every `COPY` in the Dockerfile that is not a build-stage copy."""
    sources = []
    for line in re.findall(r"^COPY\s+(.+)$", DOCKERFILE, flags=re.MULTILINE):
        if line.startswith("--from"):
            continue
        *names, _destination = line.split()
        sources.extend(names)
    return sources


def test_entrypoint_is_the_installed_console_script():
    script = re.search(r"^ai-dial-catalog-resolver = ", PYPROJECT, flags=re.MULTILINE)
    assert script, "pyproject.toml must declare the console script"
    assert 'ENTRYPOINT ["ai-dial-catalog-resolver"]' in DOCKERFILE


def test_the_package_is_built_and_installed_in_the_image():
    assert "poetry build" in DOCKERFILE
    assert "dist/*.whl" in DOCKERFILE


def test_every_copied_path_exists():
    for source in copy_sources():
        assert (ROOT / source.rstrip("/")).exists(), source


def test_sources_come_from_the_package_only():
    sources = copy_sources()
    assert "src/" in sources
    assert not [s for s in sources if s.endswith(".py")], "flat modules are gone"


def test_dev_only_directories_stay_out_of_the_image():
    ignored = (ROOT / ".dockerignore").read_text().split()
    assert {"overlay/", "tools/"} <= set(ignored)
    # poetry build needs the readme, so it must not be ignored
    assert "README.md" not in ignored


def test_license_files_are_available_to_the_build():
    ignored = (ROOT / ".dockerignore").read_text().split()
    assert "LICENSE" not in ignored
    assert any("LICENSE" in source for source in copy_sources())
