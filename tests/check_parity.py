"""Assert that yamlcore parses YAML the same way `yq` does.

The resolver replaced a `yq`-based pipeline, so this is the check that the
replacement reads the same bytes the same way. It is a tool rather than a
pytest case because it needs `yq` on PATH and a real corpus to run against --
point it at any consumer repo and catalog:

    tests/check_parity.py ../consumer-repo ../models-catalog

With no arguments it checks the bundled fixtures, which need no external repo.
"""

import json
import pathlib
import shlex
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import yamlcore

DEFAULT_ROOTS = [pathlib.Path(__file__).resolve().parent / "fixtures"]


def check(path):
    """Compare one file. Returns None when equal, else a description."""
    reference = subprocess.run(
        f"yq -o=json '.' {shlex.quote(str(path))} | jq .",
        shell=True,
        capture_output=True,
        text=True,
        check=False,
    )
    if reference.returncode != 0:
        return f"yq/jq failed: {reference.stderr.strip()}"

    mine = json.dumps(yamlcore.load(path), indent=2, ensure_ascii=False) + "\n"
    if mine == reference.stdout:
        return None

    for number, (expected, got) in enumerate(
        zip(reference.stdout.splitlines(), mine.splitlines()), start=1
    ):
        if expected != got:
            return f"line {number}:\n    yq:       {expected!r}\n    yamlcore: {got!r}"
    return (
        f"length differs: yq={len(reference.stdout.splitlines())} "
        f"yamlcore={len(mine.splitlines())}"
    )


def main(argv):
    roots = [pathlib.Path(a) for a in argv] or DEFAULT_ROOTS
    paths = sorted({p for root in roots for p in root.rglob("*.y*ml")})
    if not paths:
        sys.exit(f"no YAML files found under: {', '.join(str(r) for r in roots)}")

    bad = 0
    for path in paths:
        problem = check(path)
        if problem:
            bad += 1
            print(f"\n=== MISMATCH: {path}\n  {problem}")

    print(f"\nchecked {len(paths)} files, {bad} mismatched")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
