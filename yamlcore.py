"""YAML reading and writing, matched to `yq` (go-yaml v3).

The pipeline this replaces shelled out to `yq`, so the resolver has to parse
YAML the same way go-yaml does or it silently changes catalog values. The two
libraries disagree in one place that matters:

    displayVersion: 2025-08-07

go-yaml leaves that a string; every Python YAML library resolves it to a date,
which both changes the value and makes the document unserialisable as JSON.
Twelve catalog files hit this today.

ruamel's YAML 1.2 mode gets everything else right on its own -- 022 is decimal
22 rather than octal 18, 1_000 is 1000, `no`/`yes`/`on` stay strings, and
`1:30` is not sexagesimal -- so only the timestamp needs overriding. That claim
is checked against `yq` itself by tests/check_parity.py.
"""

import io
import pathlib
import re

from ruamel.yaml import YAML

__all__ = ["dump", "load", "loads"]

# go-yaml accepts an uppercase base prefix (0XFF -> 255); ruamel's 1.2 schema
# only matches the lowercase form and leaves "0XFF" a string. Neither appears
# in the catalog, but "matched to yq" is worth keeping literally true.
_UPPER_BASE = re.compile(r"^[-+]?0[XxOo][0-9a-fA-F_]+$")


def _construct_int(loader, node):
    text = loader.construct_scalar(node).replace("_", "")
    sign, digits = (text[0], text[1:]) if text[:1] in "+-" else ("", text)
    prefix = digits[:2].lower()
    if prefix == "0x":
        return int(sign + digits[2:], 16)
    if prefix == "0o":
        return int(sign + digits[2:], 8)
    return int(sign + digits, 10)


def _reader():
    yaml = YAML(typ="safe")
    yaml.version = (1, 2)
    # The one real divergence: keep timestamps as the strings go-yaml returns.
    yaml.constructor.add_constructor(
        "tag:yaml.org,2002:timestamp",
        lambda loader, node: loader.construct_scalar(node),
    )
    yaml.resolver.add_implicit_resolver(
        "tag:yaml.org,2002:int", _UPPER_BASE, list("-+0")
    )
    yaml.constructor.add_constructor("tag:yaml.org,2002:int", _construct_int)
    return yaml


def _writer():
    yaml = YAML(typ="safe")
    yaml.default_flow_style = False
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 1 << 30  # never wrap; `yq -P` wraps mid-word at column 80
    yaml.allow_unicode = True
    return yaml


_READER = _reader()
_WRITER = _writer()


def load(path):
    """Parse one YAML document from `path`."""
    return _READER.load(pathlib.Path(path).read_text(encoding="utf-8"))


def loads(text):
    """Parse one YAML document from a string."""
    return _READER.load(text)


def dump(data):
    """Render `data` as block YAML.

    Deliberately not byte-identical to `yq -P`, which quotes keys it reads as
    YAML 1.1 booleans ("n": 1), wraps long scalars mid-word, and picks quote
    styles by its own rules. Reproducing that would mean reimplementing
    go-yaml's emitter; the contract kept here is semantic instead -- the
    document reloads to exactly the data that was written, which
    tests/check_parity.py verifies over the whole resolved tree.
    """
    buffer = io.StringIO()
    _WRITER.dump(data, buffer)
    return buffer.getvalue()
