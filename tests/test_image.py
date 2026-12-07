"""The Dockerfile copies what the resolver needs at run time, and nothing is missed."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text()
# Modules the resolver imports, found from its own import lines.
LOCAL_MODULES = {path.stem for path in ROOT.glob("*.py")}


def copied():
    """The sources of every `COPY` that is not a dependency file or a build-stage copy."""
    sources = []
    for line in re.findall(r"^COPY\s+(.+)$", DOCKERFILE, flags=re.MULTILINE):
        if line.startswith("--from"):
            continue
        *names, _destination = line.split()
        sources.extend(
            name for name in names if name not in ("pyproject.toml", "poetry.lock")
        )
    return sources


def imported_modules():
    """Local modules imported (transitively) by resolve.py."""
    seen, todo = set(), ["resolve"]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        text = (ROOT / f"{name}.py").read_text()
        todo.extend(
            module
            for module in re.findall(r"^\s*(?:import|from)\s+(\w+)", text, re.MULTILINE)
            if module in LOCAL_MODULES
        )
    return seen


def test_every_imported_module_is_copied():
    sources = copied()
    missing = [m for m in sorted(imported_modules()) if f"{m}.py" not in sources]
    assert not missing, f"Dockerfile COPY is missing {missing}"


def test_no_module_is_copied_that_does_not_exist():
    for source in copied():
        assert (ROOT / source.rstrip("/")).exists(), source


def test_every_schema_file_is_copied():
    assert "schemas/" in copied()
    assert sorted(path.name for path in (ROOT / "schemas").glob("*.json"))


def test_dev_only_directories_stay_out_of_the_image():
    ignored = (ROOT / ".dockerignore").read_text().split()
    assert {"overlay/", "tools/"} <= set(ignored)
