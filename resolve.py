#!/usr/bin/env python3
"""Resolve catalog resources, group fragments and consumer overrides into resolved/.

Run from a consumer repository, which supplies the config. One config file
describes one environment; run the resolver once per config file:

    cd consumer-repo
    ../ai-dial-catalog-resolver/resolve.py --config dev.yaml

Every path in the pipeline is derived from the config file's location, not from
this script's, so the resolver is a standalone versioned dependency alongside
the catalog. A config only has to state what it changes -- everything global
falls back to DEFAULTS below, so pinning the version it expects is opt-in,
mirroring how `catalog` pins the catalog:

    resolver:
      ref: v1.0.0

The pipeline is one pass for every resource kind (see kinds.py):

    catalog documents -> include/exclude per kind -> group fragments (in order)
        -> consumer resources/ (override or standalone) -> @{...} references
        -> resolved/<kind>.<name>.<format>

A port of the original resolve.sh, with a deliberate behaviour change in a case
where the shell version could only crash; everything else was verified
byte-for-byte identical against a golden tree captured from it:

  * a model with no spec.upstreams is left alone rather than aborting the run
    on a jq "Cannot iterate over null"

Semantics inherited from the jq original that are easy to get wrong, and are
therefore spelled out at each site below: `//` falls back on `false` as well as
`null`; `keys` is sorted where `to_entries` is insertion-ordered; and a `null`
on the right-hand side of a merge deletes the key.
"""

from __future__ import annotations

__version__ = "0.1.0"

import argparse
import copy
import json
import os
import pathlib
import re
import sys
from dataclasses import dataclass


def _ensure_dependencies():
    """Re-exec under the project venv if the current interpreter lacks ruamel.

    `python3 resolve.py` is what people actually type, and on a machine with no
    system-wide ruamel that fails with a bare ImportError from two files deep.
    Hand off to .venv if it is there, and otherwise say exactly how to build it.
    """
    try:
        import ruamel.yaml  # noqa: F401

        return
    except ImportError:
        pass

    here = pathlib.Path(__file__).resolve().parent
    venv_python = here / ".venv/bin/python"

    # The identity check stops an exec loop if the venv itself is incomplete.
    if venv_python.is_file() and pathlib.Path(sys.executable).resolve() != venv_python:
        os.execv(
            str(venv_python),
            [str(venv_python), str(pathlib.Path(__file__).resolve()), *sys.argv[1:]],
        )

    sys.exit(
        "Error: ruamel.yaml is not installed for this interpreter.\n"
        f"  cd {here} && POETRY_VIRTUALENVS_IN_PROJECT=true poetry install --no-root"
    )


_ensure_dependencies()

from ruamel.yaml import YAMLError

import apply
import catalog_source
import kinds
import schemas
import terraform
import yamlcore

YAML_SUFFIXES = {".yaml", ".yml"}


# ---------------------------------------------------------------------------
# Configuration defaults
# ---------------------------------------------------------------------------
#
# Every global setting a consumer config may carry, and the value used when it
# leaves that setting out. A config states only what it changes; anything
# absent resolves here, so the common layout needs no configuration at all.
# Each kind's Terraform defaults live with the kind, in kinds.py.
#
# Read these through setting() rather than config.get(), so a default is
# stated once here instead of repeated at each call site.
DEFAULTS = {
    "resolver": {
        "repo": "../ai-dial-catalog-resolver",
        # Unpinned. Setting a release tag here makes resolve.py refuse to run
        # as any other version -- see check_pinned_version.
        "ref": None,
    },
    # Where the models catalog lives. `location` is a local directory, an
    # HTTPS git URL (pinned by `ref`: branch, tag or SHA) or an HTTPS archive
    # link; `source` is inferred from it when unset. See catalog_source.
    "catalog": {
        "location": "https://github.com/epam/ai-dial-resource-catalog.git",
        "ref": "development",
        # The catalog root: every resource document under it is read.
        "path": "",
        "source": None,
        "tokenEnv": "CATALOG_TOKEN",
    },
    # What a document that breaks its schema costs: `warn` reports it and goes
    # on, `error` fails the run, `off` skips the check. See schemas.py.
    "validate": "warn",
    "groupsPath": "groups/",
    # Where consumer documents (overrides and standalone resources) are read
    # from: a directory, or a list of them applied in order. Output is written
    # to `output.path` as `output.format` (`-f` wins). Relative paths are under
    # the project root.
    "resourcesPath": "resources/",
    "output": {"path": "resolved/", "format": None, "prune": False},
    # Terraform output: link a reference to another generated resource (a
    # model's `catalogSchemaId`, a key's `roles`) as an expression instead of a
    # string. Read through link_references(), not setting(): `false` is a real
    # value here, and setting() would turn it back into this default.
    "terraform": {"linkReferences": True},
    # Pushing the resolved documents to a DIAL Core, for testing only. Off
    # unless `enabled` or --apply; exactly one of `apiKey` and `bearerToken` is
    # set, as an "@{env.NAME}" reference.
    "apply": {
        "enabled": False,
        "url": None,
        "apiKey": None,
        "bearerToken": None,
        "timeout": 30,
        "insecure": False,
    },
}


class ResolveError(Exception):
    """A fatal, user-facing configuration error."""


# ---------------------------------------------------------------------------
# jq compatibility shims
# ---------------------------------------------------------------------------


def alt(value, fallback):
    """jq's `//` -- falls back on `false` as well as on `null`."""
    return fallback if value is None or value is False else value


def tostring(value):
    """jq's `tostring` -- strings pass through, everything else is compact JSON."""
    if isinstance(value, str):
        return value
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def getpath(document, path):
    """jq's `getpath` -- walk dotted keys, yielding None at the first miss."""
    current = document
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
        if current is None:
            return None
    return current


def setting(config, *path):
    """Read a global config value, falling back to DEFAULTS at the same path.

    Mirrors alt()'s treatment of `false` as absent, so a key present but empty
    resolves to its default rather than to a falsy value the caller would then
    have to re-check.
    """
    value = getpath(config, path)
    return getpath(DEFAULTS, path) if value is None or value is False else value


# Placeholders that path settings used before they took "@{}" references.
# The lookbehind keeps "@{name}" (the new spelling) from matching "{name}".
_LEGACY_PLACEHOLDER = re.compile(r"(?<!@)\{(env|name|spec\.overrideName|bucket|path)\}")


def expand_setting(text, setting, context=None):
    """Expand "@{}" references in one config setting; fail on a legacy "{env}".

    A leftover "{env}" would otherwise become a directory or bucket literally
    named that, so unlike model data it is an error rather than a pass-through.
    """
    legacy = _LEGACY_PLACEHOLDER.search(text)
    if legacy:
        raise ResolveError(
            f"{setting}: '{legacy.group(0)}' is no longer supported -- use "
            "a literal environment name or @{env.NAME}"
        )
    return tostring(expand_references(text, setting, context))


def path_setting(config, *path):
    """Read a path setting from the config root, falling back to DEFAULTS.

    Nothing else at the root is defaulted: selection and groups live under
    `resources.<section>` and are deliberately config-owned, with nothing
    merged in from a shared layer.
    """
    return expand_setting(setting(config, *path), ".".join(path))


# ---------------------------------------------------------------------------
# Selectors
# ---------------------------------------------------------------------------
#
# The DSL is one or more `.<path> (==|!=) '<value>'` clauses, combined with
# " && " and " || ": a selector is one or more " || "-joined groups, each
# itself one or more " && "-joined clauses. "&&" binds tighter than "||",
# with no parentheses -- the only grammar possible without them, and the
# conventional one. This mirrors resolve.sh's original regex for a single
# clause, including its limits: the path charset excludes "-", and a value
# containing " && " or " || " splits wrongly and is then rejected. Both fail
# loudly.

_CLAUSE = re.compile(
    r"""\.(?P<path>[A-Za-z0-9_.]+)\s*(?P<op>==|!=)\s*["'](?P<value>.*)["']""",
    re.DOTALL,
)

# The metacharacters resolve.sh's sed escapes. "]" and "-" are absent there and
# absent here: both are literal outside a character class in ERE and in `re`.
_GLOB_META = re.compile(r"[.\[\\^$()+?{}|]")


def glob_to_regex(pattern):
    """Translate a "*" glob to an anchored regex, as resolve.sh's sed does."""
    escaped = _GLOB_META.sub(lambda match: "\\" + match.group(0), pattern)
    return re.compile(escaped.replace("*", ".*"), re.DOTALL)


def clause_matches(document, clause):
    parsed = _CLAUSE.fullmatch(clause)
    if parsed is None:
        raise ResolveError(f"unsupported selector: {clause}")

    value = getpath(document, parsed["path"].split("."))
    # jq's `getpath(...) // empty | tostring`: null *and* false both collapse
    # to the empty string, so `.flag == "false"` never matches a real `false`.
    actual = "" if value is None or value is False else tostring(value)

    expected = parsed["value"]
    if "*" in expected:
        hit = glob_to_regex(expected).fullmatch(actual) is not None
    else:
        hit = actual == expected

    return hit if parsed["op"] == "==" else not hit


def selector_matches(document, selector):
    """OR of " || "-joined groups; each group ANDs its " && "-joined clauses."""
    return any(
        all(clause_matches(document, clause) for clause in group.split(" && "))
        for group in selector.split(" || ")
    )


def rule_matches(document, rule):
    """Group rule: an explicit `names` hit, or a `select` match.

    A rule with neither matches every document, so a group with no condition
    applies to all documents of its kind.
    """
    names = alt(rule.get("names"), [])
    selector = alt(rule.get("select"), "")
    if not names and not selector:
        return True
    if document.get("name") in names:
        return True
    return bool(selector) and selector_matches(document, selector)


def matches_selection(document, names, selector, default_when_empty):
    """include/exclude: `names` OR `select`.

    With neither configured the result is `default_when_empty` -- true for
    `include` (no rules means everything) and false for `exclude` (no rules
    means nothing).
    """
    if document.get("name") in names:
        return True
    if selector and selector_matches(document, selector):
        return True
    return not names and not selector and default_when_empty


# ---------------------------------------------------------------------------
# Merge and expansion
# ---------------------------------------------------------------------------


def deep_merge(left, right):
    """Recursive map merge. Arrays replace; a null on the right deletes the key.

    The right-hand value is deep-copied when it replaces rather than merges.
    jq values are immutable, so the original could alias freely; here a group
    fragment is loaded once and merged into many models, and without the copy
    every one of them would share the fragment's `upstreams` list, so an
    in-place change to one model's list would show up in all the others.
    """
    if isinstance(left, dict) and isinstance(right, dict):
        merged = dict(left)
        for key, value in right.items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = deep_merge(merged.get(key), value)
        return merged
    return copy.deepcopy(right) if isinstance(right, (dict, list)) else right


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_PATH_SEGMENT = re.compile(r"[A-Za-z0-9_-]+\Z")


def _tokenize_references(text, where):
    """Split a string into literal text and ("ref", body) parts.

    "@@{" is an escape for a literal "@{"; any other "@{" must be closed by a
    "}" and hold a non-empty body. Everything else (including "${...}") is
    plain text, so downstream tools keep their own placeholders.
    """
    parts = []
    literal = []
    index = 0
    while index < len(text):
        if text.startswith("@@{", index):
            literal.append("@{")
            index += 3
        elif text.startswith("@{", index):
            close = text.find("}", index + 2)
            if close == -1:
                raise ResolveError(f"{where}: unterminated '@{{' in {text!r}")
            body = text[index + 2 : close].strip()
            if not body:
                raise ResolveError(f"{where}: empty reference '@{{}}' in {text!r}")
            if literal:
                parts.append("".join(literal))
                literal = []
            parts.append(("ref", body))
            index = close + 1
        else:
            literal.append(text[index])
            index += 1
    if literal:
        parts.append("".join(literal))
    return parts


def expand_references(document, referenced_by, context=None):
    """Expand "@{env.NAME}" and "@{path}" in every string value of a document.

    "env.NAME" reads the process environment and fails when unset. Any
    "run.*" fails ("run.env" was removed with multi-environment configs), and
    is never looked up in the document, so a field called `run` cannot be
    reached through it. Any other body is a dotted
    path into this same document, resolved against its final merged form (or
    against `context`, when a setting rather than a document is expanded):
    references may chain, must end in a scalar, and cycles or missing targets
    fail. A string that is exactly one reference keeps the scalar's type;
    otherwise values are embedded as text. Substituted environment text is
    not scanned again. Keys are never expanded.
    """
    resolved = {}
    stack = []
    root = document if context is None else context

    def lookup(path):
        current = root
        for key in path:
            if not isinstance(current, dict) or current.get(key) is None:
                raise ResolveError(
                    f"{referenced_by}: reference '@{{{'.'.join(path)}}}' "
                    "points to a field that does not exist"
                )
            current = current[key]
        return current

    def field(body):
        path = body.split(".")
        if not all(_PATH_SEGMENT.match(segment) for segment in path):
            raise ResolveError(f"{referenced_by}: invalid reference '@{{{body}}}'")
        if body in resolved:
            return resolved[body]
        if body in stack:
            cycle = " -> ".join([*stack[stack.index(body) :], body])
            raise ResolveError(f"{referenced_by}: reference cycle {cycle}")
        value = lookup(path)
        if isinstance(value, (dict, list)):
            raise ResolveError(
                f"{referenced_by}: reference '@{{{body}}}' must point to a "
                "scalar, not a map or list"
            )
        if isinstance(value, str):
            stack.append(body)
            try:
                value = expand(value)
            finally:
                stack.pop()
        resolved[body] = value
        return value

    def environment_variable(body):
        name = body[len("env.") :]
        if not _ENV_NAME.match(name):
            raise ResolveError(f"{referenced_by}: invalid reference '@{{{body}}}'")
        if name not in os.environ:
            raise ResolveError(
                f"env var ${name} referenced by {referenced_by} is not set"
            )
        return os.environ[name]

    def run(body):
        raise ResolveError(
            f"{referenced_by}: '@{{{body}}}' is no longer supported -- "
            "@{run.env} was removed; write the environment name literally "
            "or use @{env.NAME}"
        )

    def kind(body):
        if body.startswith("env."):
            return environment_variable
        return run if body.startswith("run.") else field

    def expand(text):
        parts = _tokenize_references(text, referenced_by)
        values = [
            part if isinstance(part, str) else kind(part[1])(part[1]) for part in parts
        ]
        if len(parts) == 1 and not isinstance(parts[0], str):
            return values[0]
        return "".join(tostring(value) for value in values)

    def walk(value):
        if isinstance(value, str):
            return expand(value)
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value

    return walk(document)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------
#
# Every YAML file the pipeline reads, in the catalog or in a resource
# directory, is one resource document: an envelope (`apiVersion`, `kind`,
# `name`, optional `labels`, `metadata` and `spec`) identified by its
# `(kind, name)`. The
# kind comes from the file's own `kind:` field, never from where it sits.

FORMATS = ("json", "yaml", "tf", "tf.json")
TERRAFORM_FORMATS = ("tf", "tf.json")
ENVELOPE_FIELDS = {"apiVersion", "kind", "name", "labels", "metadata", "spec"}


@dataclass
class Document:
    kind: kinds.Kind
    name: str
    data: dict
    path: pathlib.Path


def yaml_files(directory):
    """Every *.yaml/*.yml under `directory`, skipping hidden names, sorted by path."""
    found = []
    for current, directories, files in os.walk(directory):
        directories[:] = [name for name in directories if not name.startswith(".")]
        found.extend(
            pathlib.Path(current) / name
            for name in files
            if not name.startswith(".") and pathlib.Path(name).suffix in YAML_SUFFIXES
        )
    return sorted(found, key=str)


def load_yaml(path):
    try:
        return yamlcore.load(path)
    except (YAMLError, UnicodeDecodeError) as error:
        detail = str(error).strip().splitlines()[0] if str(error).strip() else ""
        raise ResolveError(f"{path}: not valid YAML: {detail}".rstrip(": ")) from None


def check_api_version(path, data, what):
    """Fail unless `apiVersion` is the one accepted value."""
    value = data.get("apiVersion")
    if value != kinds.API_VERSION:
        raise ResolveError(
            f"{path}: apiVersion must be {kinds.API_VERSION} for {what}, "
            f"found {value!r}"
        )


def read_document(path):
    """Load and check one resource document."""
    data = load_yaml(path)
    if not isinstance(data, dict) or not alt(data.get("kind"), ""):
        raise ResolveError(
            f"{path}: not a resource document (expected a mapping with "
            "apiVersion, kind and name)"
        )

    kind_name = data["kind"]
    if kind_name == "Group":
        raise ResolveError(
            f"{path}: kind Group is not a resource kind; groups belong in groupsPath"
        )
    kind = kinds.by_name(kind_name) if isinstance(kind_name, str) else None
    if kind is None:
        supported = ", ".join(entry.name for entry in kinds.KINDS)
        raise ResolveError(
            f"{path}: unknown kind {kind_name!r}; supported kinds: {supported}"
        )

    unknown = sorted(str(key) for key in set(data) - ENVELOPE_FIELDS)
    if unknown:
        raise ResolveError(
            f"{path}: unknown fields: {', '.join('.' + key for key in unknown)}"
        )

    check_api_version(path, data, f"kind {kind.name}")

    name = data.get("name")
    if not isinstance(name, str) or not name:
        raise ResolveError(f"{path}: {kind.name} has no name")
    if "/" in name or "\\" in name:
        raise ResolveError(f"{path}: name {name!r} must not contain a path separator")

    return Document(kind, name, data, path)


def load_documents(directory):
    """Index every document under `directory` by `(kind name, name)`."""
    index = {}
    for path in yaml_files(directory):
        document = read_document(path)
        key = (document.kind.name, document.name)
        if key in index:
            raise ResolveError(
                f"duplicate {key[0]} '{key[1]}' in {index[key].path} and {path}"
            )
        index[key] = document
    return index


# ---------------------------------------------------------------------------
# Config sections
# ---------------------------------------------------------------------------

SECTION_KEYS = ("include", "exclude", "groups")


def _placement_moved(where):
    return (
        f"'{where}' was replaced by 'metadata.{where.rsplit('.', 1)[1]}' in the "
        "resource documents and group fragments: placement belongs to each "
        "resource, so set it there (a group with "
        '`metadata: {path: "@{name}"}` covers a whole kind)'
    )


def _terraform_removed(where):
    if where.startswith("resources."):
        left = ""
    else:
        left = (
            "; 'terraform.schema' and 'terraform.linkReferences' are the only "
            "settings left in 'terraform'"
        )
    return (
        f"'{where}' was removed: the Terraform resource type is fixed per kind and "
        "the provider computes `name` (DIAL Core derives it from the path), so "
        f"there is nothing to set per kind{left}"
    )


# Settings an earlier release read, each with what to do instead. Rejecting
# them (rather than ignoring them) is what keeps a stale config from silently
# resolving the wrong thing.
REMOVED_SETTINGS = (
    (("include",), "'include' moved to 'resources.models.include'"),
    (("exclude",), "'exclude' moved to 'resources.models.exclude'"),
    (("groups",), "'groups' moved to 'resources.models.groups'"),
    (
        ("env",),
        (
            "'env.path' was replaced by 'resourcesPath' (a directory, or a list "
            "of directories applied in order, holding overrides and roles together)"
        ),
    ),
    *(
        (("terraform", key), _terraform_removed(f"terraform.{key}"))
        for key in ("resourceType", "name")
    ),
    *(
        (("terraform", key), _placement_moved(f"terraform.{key}"))
        for key in ("bucket", "path")
    ),
    *(
        (
            ("resources", kind.section, "terraform", key),
            _placement_moved(f"resources.{kind.section}.terraform.{key}"),
        )
        for kind in kinds.KINDS
        for key in ("bucket", "path")
    ),
    *(
        (
            ("resources", kind.section, "terraform"),
            _terraform_removed(f"resources.{kind.section}.terraform"),
        )
        for kind in kinds.KINDS
    ),
    (
        ("catalog", "schema"),
        "'catalog.schema' was removed because it was never read",
    ),
    (("roles", "schema"), "'roles.schema' was removed because it was never read"),
)


def _has_path(config, path):
    current = config
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return False
        current = current[key]
    return True


def link_references(config):
    """`terraform.linkReferences`: True unless the config sets it to false."""
    block = config.get("terraform")
    value = block.get("linkReferences") if isinstance(block, dict) else None
    if value is None:
        return DEFAULTS["terraform"]["linkReferences"]
    if not isinstance(value, bool):
        raise ResolveError(
            f"terraform.linkReferences must be true or false, not {value!r}"
        )
    return value


def reject_removed_settings(config):
    for path, message in REMOVED_SETTINGS:
        if _has_path(config, path):
            raise ResolveError(message)


def resource_sections(config):
    """`resources.<section>` settings, validated, keyed by kind name."""
    resources = config.get("resources")
    if resources is None:
        return {}
    if not isinstance(resources, dict):
        raise ResolveError("resources must be a mapping of section names")

    sections = {}
    for section, body in resources.items():
        kind = kinds.by_section(section)
        if kind is None:
            supported = ", ".join(entry.section for entry in kinds.KINDS)
            raise ResolveError(
                f"resources.{section}: unknown section; supported sections: {supported}"
            )
        where = f"resources.{section}"
        body = {} if body is None else body
        if not isinstance(body, dict):
            raise ResolveError(f"{where} must be a mapping")
        for key in body:
            if key not in SECTION_KEYS:
                raise ResolveError(
                    f"{where}.{key}: unknown key; supported keys: "
                    f"{', '.join(SECTION_KEYS)}"
                )
        groups = body.get("groups")
        if groups is not None and not (
            isinstance(groups, list) and all(isinstance(rule, dict) for rule in groups)
        ):
            raise ResolveError(f"{where}.groups must be a list of rules")
        sections[kind.name] = body
    return sections


def _selection(settings, where, key):
    """The `(names, select)` of an include/exclude mapping, or None when absent."""
    block = settings.get(key)
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ResolveError(f"{where}.{key} must be a mapping")
    for field in block:
        if field not in ("names", "select"):
            raise ResolveError(f"{where}.{key}.{field}: unknown key")
    names = alt(block.get("names"), [])
    select = alt(block.get("select"), "")
    if not isinstance(names, list) or not isinstance(select, str):
        raise ResolveError(f"{where}.{key}: names must be a list and select a string")
    return names, select


def select_documents(kind, settings, documents):
    """The catalog documents of `kind` that `include`/`exclude` select.

    Only Model is selected when `include` says nothing; any other kind needs an
    explicit include. `names` and `select` are OR'd within each of the two.
    """
    where = f"resources.{kind.section}"
    include = _selection(settings, where, "include")
    exclude = _selection(settings, where, "exclude")
    explicit = include is not None and bool(include[0] or include[1])

    if include is not None and not explicit and not kind.include_by_default:
        raise ResolveError(
            f"{where}.include selects nothing; name documents with `names` or "
            "`select`, or use `select: '.name == \"*\"'` for every document"
        )
    if not explicit and not kind.include_by_default:
        return []

    selected = [
        document
        for document in documents
        if (
            not explicit
            or matches_selection(document.data, include[0], include[1], False)
        )
        and not (
            exclude is not None
            and matches_selection(document.data, exclude[0], exclude[1], False)
        )
    ]
    if explicit and not selected:
        raise ResolveError(f"{where}.include matched no {kind.name} documents")
    return selected


def load_group_fragment(fragment_path, expected_name, violations=None):
    """Load and validate a group file, returning only its mergeable patch.

    kind, apiVersion and name are mandatory, and name must equal the group's
    own name (expected_name, the key the config's `groups:` entry and the
    filename both already agree on). Only `labels`/`metadata`/`spec` are returned -- the
    identity fields are never merged into a document, or every document the
    group touches would be silently renamed to the group's own name.
    """
    fragment = load_yaml(fragment_path)
    if not isinstance(fragment, dict):
        raise ResolveError(f"{fragment_path}: kind must be Group")

    if alt(fragment.get("kind"), "") != "Group":
        raise ResolveError(f"{fragment_path}: kind must be Group")
    check_api_version(fragment_path, fragment, "Group")

    name = alt(fragment.get("name"), "")
    if not name:
        raise ResolveError(f"{fragment_path}: group has no name")
    if name != expected_name:
        raise ResolveError(
            f"{fragment_path}: name '{name}' does not match group name '{expected_name}'"
        )

    unknown = [
        "." + str(key) for key in sorted(map(str, set(fragment) - ENVELOPE_FIELDS))
    ]
    if unknown:
        raise ResolveError(f"{fragment_path}: unknown fields: {', '.join(unknown)}")

    if violations is not None:
        violations.extend(
            f"{fragment_path}: {message}"
            for message in schemas.check("group", fragment)
        )
    return {
        key: value
        for key, value in fragment.items()
        if key in ("labels", "metadata", "spec")
    }


def load_group_rules(settings, kind, groups_path, violations=None):
    """The `(rule, patch)` pairs of `resources.<section>.groups`, in order."""
    where = f"resources.{kind.section}.groups"
    rules = []
    for rule in alt(settings.get("groups"), []):
        group_name = alt(rule.get("name"), "")
        if not group_name or not isinstance(group_name, str):
            raise ResolveError(f"{where}: every rule needs a name")
        fragment_path = groups_path / f"{group_name}.yaml"
        if not fragment_path.is_file():
            raise ResolveError(f"group file not found: {fragment_path}")
        rules.append((rule, load_group_fragment(fragment_path, group_name, violations)))
    return rules


def reject_endpoint_template(settings, where):
    """`endpointTemplate` was removed; a silent ignore would drop endpoints."""
    if "endpointTemplate" in settings:
        raise ResolveError(
            f"{where}: 'endpointTemplate' is no longer supported -- set "
            "spec.endpoint in a group fragment, using @{spec.overrideName} "
            "where {spec.overrideName} was used"
        )


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def render_document(resolved, fmt, schema=None, links=None):
    """The text of one resolved document (a `kinds.Resolved`) in `fmt`.

    json and yaml carry the bare spec, whatever the kind: the document's kind
    and name are already in the filename, and its metadata only places it.
    Terraform formats render the kind's resource, with `bucket` and `path` from
    the metadata. `links`, when given, turns references to other resolved
    resources into links.
    """
    kind, name, metadata, spec = resolved
    if fmt in TERRAFORM_FORMATS:
        if kind.terraform_resource is None:
            raise ResolveError(f"{kind.name} has no Terraform resource")
        try:
            return terraform.render(
                spec,
                name,
                metadata,
                as_json=(fmt == "tf.json"),
                kind=kind,
                schema=schema,
                links=links,
            )
        except terraform.TerraformError as error:
            raise ResolveError(str(error)) from None
    if fmt == "json":
        return json.dumps(spec, indent=2, ensure_ascii=False) + "\n"
    return yamlcore.dump(spec)


def link_context(config, resolved, fmt):
    """What linking needs for this run, or None when it is off.

    Only Terraform output links, and `terraform.linkReferences: false` turns it
    off.
    """
    if fmt not in TERRAFORM_FORMATS or not link_references(config):
        return None
    try:
        index = terraform.build_link_index(resolved)
    except terraform.TerraformError as error:
        raise ResolveError(str(error)) from None
    return terraform.LinkContext(index)


def check_terraform_kinds(resolved, fmt):
    """Fail when a Terraform format would silently drop a kind it cannot render."""
    if fmt not in TERRAFORM_FORMATS:
        return
    missing = {}
    for kind, name, _, _ in resolved:
        if kind.terraform_resource is None:
            missing.setdefault(kind.name, []).append(name)
    if missing:
        listed = "; ".join(
            f"{kind} ({', '.join(names)})" for kind, names in missing.items()
        )
        raise ResolveError(
            f"format {fmt} cannot render kinds without a Terraform resource: "
            f"{listed}. Resolve them with a separate config that sets "
            "output.format to json or yaml."
        )


def output_filename(kind, name, fmt):
    return f"{kind.name.lower()}.{name}.{fmt}"


MANIFEST_NAME = ".resolver-manifest.json"


def output_prune(config):
    """`output.prune`: False unless the config sets it to true."""
    block = config.get("output")
    value = block.get("prune") if isinstance(block, dict) else None
    if value is None:
        return DEFAULTS["output"]["prune"]
    if not isinstance(value, bool):
        raise ResolveError(f"output.prune must be true or false, not {value!r}")
    return value


def read_manifest(output_dir):
    """The file names the previous run wrote, or an empty set without a manifest.

    A manifest that is not valid, or an entry that is not a bare file name, is
    an error: the manifest decides what gets deleted, so it is never guessed at.
    """
    path = output_dir / MANIFEST_NAME
    if not path.is_file():
        return set()
    try:
        files = json.loads(path.read_text(encoding="utf-8"))["files"]
        valid = isinstance(files, list) and all(isinstance(f, str) for f in files)
    except OSError, ValueError, KeyError, TypeError:
        valid = False
    if not valid:
        raise ResolveError(
            f'{path} is not a resolver manifest ({{"files": [names]}}); '
            "fix or delete it"
        )
    for name in files:
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            raise ResolveError(
                f"{path} lists {name!r}, which is not a bare file name; "
                "fix or delete the manifest"
            )
    return set(files)


def prune_output(output_dir, previous, written):
    """Delete the files the previous manifest lists and this run did not write.

    Missing files are ignored and symlinks are never followed or deleted. Then
    write the new manifest: sorted names, no timestamp, so equal output gives
    equal bytes.
    """
    for name in previous - written:
        path = output_dir / name
        if path.is_file() and not path.is_symlink():
            path.unlink()
    manifest = json.dumps({"files": sorted(written)}, indent=2) + "\n"
    (output_dir / MANIFEST_NAME).write_text(manifest, encoding="utf-8")


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def resource_directories(config, project_root):
    """The `resourcesPath` directories, in layering order."""
    configured = setting(config, "resourcesPath")
    entries = configured if isinstance(configured, list) else [configured]
    directories = []
    for entry in entries:
        if not isinstance(entry, str):
            raise ResolveError("resourcesPath must be a directory or a list of them")
        directory = project_root / expand_setting(entry, "resourcesPath")
        if not directory.is_dir():
            raise ResolveError(f"resources directory not found: {directory}")
        directories.append(directory.resolve())
    return directories


def resolve_documents(sections, catalog, directories, groups_path, violations=None):
    """Fold catalog, groups and consumer layers into `(kind, name, spec)` results.

    One pass for every kind:

      1. select catalog documents per kind (include/exclude)
      2. fold the resource directories, in order, into layers per identity
      3. classify each consumer identity: override (selected catalog match),
         error (catalog match, not selected) or standalone (no catalog match)
      4. build each document: base (catalog document, or a standalone's first
         layer), then its kind's groups in order, then the later layers
      5. default bucket, kind checks, schema check, @{...} references, the
         placement checks (always fatal), kind's prepare hook
      6. no two documents of a kind share a bucket and path

    When `violations` is a list, each schema violation of a merged document
    (and of a group file) is appended to it; the caller decides what that costs.
    A document that cannot be placed, or that shares its place with another, is
    an error whatever `violations` says.
    """
    selected = []
    for kind in kinds.KINDS:
        of_kind = [doc for doc in catalog.values() if doc.kind is kind]
        selected.extend(select_documents(kind, sections.get(kind.name, {}), of_kind))
    selected_keys = {(doc.kind.name, doc.name) for doc in selected}

    layers = {}
    for directory in directories:
        for key, document in load_documents(directory).items():
            layers.setdefault(key, []).append(document)

    for key, stack in layers.items():
        if key in catalog and key not in selected_keys:
            raise ResolveError(
                f"{stack[0].path}: {key[0]} '{key[1]}' overrides a catalog "
                f"document that is not selected by resources."
                f"{stack[0].kind.section}.include/exclude"
            )

    rules = {
        kind.name: load_group_rules(
            sections.get(kind.name, {}), kind, groups_path, violations
        )
        for kind in kinds.KINDS
    }

    entries = [(doc, layers.get((doc.kind.name, doc.name), [])) for doc in selected]
    entries += [
        (stack[0], stack[1:]) for key, stack in layers.items() if key not in catalog
    ]

    resolved = []
    for base, extra in entries:
        kind, name = base.kind, base.name
        document = base.data
        # Each rule is re-evaluated against the document's already-merged
        # state, so a group can add a field that makes a later group match.
        for rule, patch in rules[kind.name]:
            if rule_matches(document, rule):
                document = deep_merge(document, patch)
        for layer in extra:
            document = deep_merge(document, layer.data)

        where = f"{kind.name} '{name}'"
        metadata = document.get("metadata")
        if metadata is None:
            metadata = {}
        elif not isinstance(metadata, dict):
            raise ResolveError(f"{where}: metadata must be a mapping")
        document = {**document, "metadata": kinds.apply_default_bucket(kind, metadata)}

        if kind.validate is not None:
            try:
                kind.validate(document, f"{kind.name} '{name}'")
            except kinds.KindError as error:
                raise ResolveError(str(error)) from None

        schema_name = schemas.name_for(kind.name)
        if violations is not None and schema_name is not None:
            violations.extend(
                f"{kind.name} '{name}': {message}"
                for message in schemas.check(schema_name, document)
            )
        if violations is not None and kind.lint is not None:
            violations.extend(
                f"{kind.name} '{name}': {message}"
                for message in kind.lint(document, where)
            )

        document = expand_references(document, f"{kind.name.lower()} {name}")
        metadata = document["metadata"]
        try:
            kinds.check_placement(kind, metadata, where)
        except kinds.KindError as error:
            raise ResolveError(str(error)) from None
        spec = document.get("spec")
        if kind.prepare is not None:
            spec = kind.prepare(spec)
        resolved.append(kinds.Resolved(kind, name, metadata, spec))
    check_unique_placement(resolved)
    return resolved


def check_unique_placement(resolved):
    """Fail when two documents of one kind share a bucket and a path."""
    seen = {}
    for kind, name, metadata, _ in resolved:
        place = (kind.name, metadata["bucket"], metadata["path"])
        if place in seen:
            raise ResolveError(
                f"{kind.name} '{seen[place]}' and {kind.name} '{name}' both "
                f"resolve to {metadata['bucket']}/{metadata['path']}; give "
                "them different metadata.path values"
            )
        seen[place] = name


VALIDATE_MODES = ("warn", "error", "off")


def validate_mode(config, validate_only):
    """The `validate` setting, which `--validate` turns into `error`."""
    mode = setting(config, "validate")
    if mode not in VALIDATE_MODES:
        raise ResolveError(
            f"validate must be one of {', '.join(VALIDATE_MODES)}, found {mode!r}"
        )
    if validate_only:
        if mode == "off":
            raise ResolveError("--validate cannot be used with validate: off")
        return "error"
    return mode


def report_violations(violations, mode):
    """Print the schema violations, or fail the run if `mode` says so."""
    if not violations:
        return
    if mode == "error":
        count = len(violations)
        raise ResolveError(
            f"{count} schema violation{'s' if count != 1 else ''}:\n  "
            + "\n  ".join(violations)
        )
    for violation in violations:
        print(f"Warning: schema: {violation}", file=sys.stderr)


def resolve_environment(ctx):
    config, config_name, project_root, catalog_path, groups_path, fmt, schema = ctx[:7]
    validate_only = ctx[7]
    apply_config = ctx[8]
    sections = resource_sections(config)
    directories = resource_directories(config, project_root)

    output_relative = path_setting(config, "output", "path")
    # An absolute output.path is used as is; a relative one is under the project root.
    if pathlib.PurePath(output_relative).is_absolute():
        output_display = output_relative
    else:
        output_display = f"{project_root}/{output_relative}"
    output_dir = pathlib.Path(output_display)

    mode = validate_mode(config, validate_only)
    violations = None if mode == "off" else []
    catalog = load_documents(catalog_path)
    resolved = resolve_documents(
        sections, catalog, directories, groups_path, violations
    )
    report_violations(violations, mode)
    if validate_only:
        print(f"Validated {len(resolved)} documents for {config_name}")
        return
    check_terraform_kinds(resolved, fmt)

    # Render everything before touching the output directory, so a failing
    # document leaves nothing half-written behind.
    links = link_context(config, resolved, fmt)
    texts = {}
    counts = {}
    for entry in resolved:
        kind, name = entry.kind, entry.name
        texts[output_filename(kind, name, fmt)] = render_document(
            entry, fmt, schema, links
        )
        counts[kind.name] = counts.get(kind.name, 0) + 1
    if links is not None:
        try:
            terraform.check_no_cycles(links)
        except terraform.TerraformError as error:
            raise ResolveError(str(error)) from None

    prune = output_prune(config)
    previous = read_manifest(output_dir) if prune else set()
    output_dir.mkdir(parents=True, exist_ok=True)
    for filename, text in texts.items():
        (output_dir / filename).write_text(text, encoding="utf-8")
    if prune:
        prune_output(output_dir, previous, set(texts))

    for kind in kinds.KINDS:
        if kind.name in counts:
            print(
                f"Resolved {counts[kind.name]} {kind.section} for {config_name} "
                f"-> {output_display} ({fmt})"
            )
    if not texts:
        print(f"Resolved 0 documents for {config_name} -> {output_display} ({fmt})")

    if apply_config is not None:
        apply_resolved(resolved, apply_config)


def apply_resources(resolved):
    """The run's documents as apply.Resource entries, placed as their files are."""
    resources = []
    for kind, name, metadata, spec in resolved:
        if kind.collection is None:
            raise ResolveError(f"{kind.name} has no Core endpoint to apply to")
        resources.append(
            apply.Resource(
                kind=kind,
                name=name,
                spec=spec,
                bucket=metadata["bucket"],
                path=metadata["path"],
            )
        )
    return resources


def apply_resolved(resolved, settings):
    """Push the run's documents to Core, or print the plan on a dry run.

    The files are already written. Anything that did not go through makes the
    run fail, after the summary is printed.
    """
    print(
        "Note: apply is meant for testing and test environments, not production.",
        file=sys.stderr,
    )
    for warning in apply.warnings_for(settings):
        print(f"Warning: {warning}", file=sys.stderr)
    try:
        plan = apply.order(apply_resources(resolved))
        if settings.dry_run:
            print("\n".join(apply.describe_plan(plan, settings)))
            return
        result = apply.push(plan, settings)
    except apply.ApplyError as error:
        raise ResolveError(str(error)) from None
    print("\n".join(apply.report(result, settings)))
    if not result.ok:
        raise ResolveError(
            f"apply did not finish: {len(result.failed)} failed, "
            f"{len(result.skipped)} skipped"
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


DEFAULT_CONFIG = "config.yaml"


def build_parser():
    parser = argparse.ArgumentParser(
        prog="resolve.py",
        description="Render catalog resources, groups and consumer overrides into resolved/.",
    )
    parser.add_argument(
        "-c",
        "--config",
        default=None,
        metavar="PATH",
        help=f"config file, relative to the current directory (default: {DEFAULT_CONFIG})",
    )
    parser.add_argument("-e", "--env", help=argparse.SUPPRESS)
    parser.add_argument(
        "-f",
        "--format",
        default=None,
        choices=FORMATS,
        help="output format; overrides `output.format` in the config "
        "(default: json). tf and tf.json render each document as a Terraform "
        "resource, using `resources.<section>.terraform` in the config where "
        "it overrides the defaults",
    )
    parser.add_argument("--all", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--validate",
        action="store_true",
        help="check every resolved document and group file against its schema, "
        "report violations as errors and exit without writing output",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="after writing the files, push the resolved documents to the DIAL "
        "Core named by `apply.url` (for testing, not production); same as "
        "`apply.enabled: true`",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="with apply on, print the ordered plan and send nothing",
    )
    parser.add_argument(
        "--print-schema",
        default=None,
        metavar="KIND",
        help=f"print the JSON Schema of one document kind ({', '.join(schemas.NAMES)}) "
        "and exit; needs no config",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=__version__,
        help="print the resolver version and exit",
    )
    return parser


def expand_env_setting(value, where):
    """Expand "@{env.NAME}" in one config string.

    Only environment references make sense here: there is no resource document
    to resolve a field reference against, so any other "@{...}" is an error. An
    unset variable fails before anything is fetched.
    """
    out = []
    for part in _tokenize_references(value, where):
        if isinstance(part, str):
            out.append(part)
            continue
        body = part[1]
        name = body[len("env.") :]
        if not body.startswith("env.") or not _ENV_NAME.match(name):
            raise ResolveError(
                f"{where}: only @{{env.NAME}} references are allowed here, "
                f"found '@{{{body}}}'"
            )
        if name not in os.environ:
            raise ResolveError(f"env var ${name} referenced by {where} is not set")
        out.append(os.environ[name])
    return "".join(out)


def expand_catalog_setting(config, key):
    """Read a catalog setting, expanding "@{env.NAME}" in it."""
    where = f"catalog.{key}"
    value = setting(config, "catalog", key)
    if not isinstance(value, str):
        raise ResolveError(f"{where} must be a string")
    return expand_env_setting(value, where)


APPLY_KEYS = ("enabled", "url", "apiKey", "bearerToken", "timeout", "insecure")


def apply_settings(config, args):
    """The validated `apply` settings, or None when apply is off.

    `--apply` turns it on whatever `apply.enabled` says; there is no way to turn
    it off from the command line, since it is off unless asked for. Everything
    is checked here, before the catalog is fetched or a file is written.
    """
    block = config.get("apply")
    if block is not None and not isinstance(block, dict):
        raise ResolveError("apply must be a mapping")
    block = block or {}
    for key in block:
        if key not in APPLY_KEYS:
            raise ResolveError(
                f"apply.{key}: unknown key; supported keys: {', '.join(APPLY_KEYS)}"
            )
    enabled = block.get("enabled", DEFAULTS["apply"]["enabled"])
    if not isinstance(enabled, bool):
        raise ResolveError(f"apply.enabled must be true or false, not {enabled!r}")
    enabled = enabled or args.apply
    if args.dry_run and not enabled:
        raise ResolveError("--dry-run needs apply: pass --apply or set apply.enabled")
    if not enabled:
        return None
    if args.validate:
        raise ResolveError("--validate and apply cannot be combined")

    insecure = block.get("insecure", DEFAULTS["apply"]["insecure"])
    if not isinstance(insecure, bool):
        raise ResolveError(f"apply.insecure must be true or false, not {insecure!r}")
    timeout = block.get("timeout", DEFAULTS["apply"]["timeout"])
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or timeout <= 0
    ):
        raise ResolveError(f"apply.timeout must be a positive number, not {timeout!r}")

    url = block.get("url")
    if not isinstance(url, str) or not url:
        raise ResolveError("apply is on but apply.url is not set")
    credentials = {}
    for key, what in (("apiKey", "key"), ("bearerToken", "token")):
        value = block.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not value:
            raise ResolveError(f"apply.{key} must be an @{{env.NAME}} reference")
        if not re.fullmatch(r"@\{env\.[A-Za-z_][A-Za-z0-9_]*\}", value):
            raise ResolveError(
                f"apply.{key} must be an @{{env.NAME}} reference, "
                f"never the {what} itself"
            )
        credentials[key] = value
    if not credentials:
        raise ResolveError(
            "apply is on but neither apply.apiKey nor apply.bearerToken is set"
        )
    if len(credentials) > 1:
        raise ResolveError("set only one of apply.apiKey and apply.bearerToken")
    ((credential_key, reference),) = credentials.items()
    try:
        url = expand_env_setting(url, "apply.url")
        apply.check_url(url)
    except apply.ApplyError as error:
        raise ResolveError(str(error)) from None
    credential = expand_env_setting(reference, f"apply.{credential_key}")
    if not credential:
        raise ResolveError(f"apply.{credential_key}: the referenced env var is empty")
    return apply.Settings(
        url=url,
        api_key=credential if credential_key == "apiKey" else None,
        bearer_token=credential if credential_key == "bearerToken" else None,
        timeout=timeout,
        insecure=insecure,
        dry_run=args.dry_run,
    )


def check_pinned_version(config):
    """Refuse to run if the config pins a resolver version this isn't.

    `resolver.ref` is the git ref a consumer pins, mirroring how `catalog.ref`
    pins the catalog. Pinning exists to make a run reproducible, so a ref that
    isn't a release tag (a branch, a bare SHA) cannot satisfy it and is
    reported the same way a wrong version is.

    Unpinned is the default: with no `resolver.ref` the check is skipped, so a
    consumer opts into version enforcement rather than out of it. That is also
    what makes developing the resolver itself against a consumer repo work.
    """
    ref = setting(config, "resolver", "ref")
    if not ref:
        return

    pinned = ref.removeprefix("v")
    if pinned != __version__:
        raise ResolveError(
            f"config pins resolver {ref}, but this is ai-dial-catalog-resolver v{__version__}\n"
            f"       check out {ref} of the resolver, or update resolver.ref in the config"
        )


def output_format(config, args):
    """`-f`, else `output.format`, else json."""
    fmt = args.format or setting(config, "output", "format") or "json"
    if fmt not in FORMATS:
        raise ResolveError(
            f"output.format {fmt!r} is not supported; use one of {', '.join(FORMATS)}"
        )
    return fmt


def run(args):
    if args.print_schema is not None:
        if args.validate:
            raise ResolveError("--print-schema and --validate cannot be combined")
        if args.print_schema not in schemas.NAMES:
            raise ResolveError(
                f"--print-schema: unknown kind {args.print_schema!r}; "
                f"choose from {', '.join(schemas.NAMES)}"
            )
        sys.stdout.write(schemas.dumps(args.print_schema))
        return

    if args.env or args.all:
        flag = "--all" if args.all else "--env"
        raise ResolveError(
            f"{flag} was removed -- a config describes one environment; "
            "pass that environment's config with --config"
            + (", once per config file" if args.all else "")
        )

    config_path = pathlib.Path(args.config or DEFAULT_CONFIG)
    if not config_path.is_file():
        if args.config is None:
            raise ResolveError(
                f"no {DEFAULT_CONFIG} in {pathlib.Path.cwd()}; pass --config"
            )
        raise ResolveError(f"config file not found: {config_path}")
    config_path = config_path.resolve()

    project_root = config_path.parent
    config = yamlcore.load(config_path)

    check_pinned_version(config)

    if "environments" in config:
        raise ResolveError(
            "'environments' was removed -- a config describes one environment; "
            "split each environment into its own config file and run the "
            "resolver once per file"
        )

    if "base" in config:
        raise ResolveError(
            "config section 'base' was renamed to 'catalog', and its 'repo' key "
            "to 'location'; update the config (see README)"
        )

    reject_removed_settings(config)
    link_references(config)
    fmt = output_format(config, args)
    apply_config = apply_settings(config, args)

    location = expand_catalog_setting(config, "location")
    ref = expand_catalog_setting(config, "ref")
    catalog_dir = expand_catalog_setting(config, "path")
    explicit_token_env = getpath(config, ("catalog", "tokenEnv")) is not None

    try:
        with catalog_source.open_catalog(
            location,
            ref,
            setting(config, "catalog", "source"),
            setting(config, "catalog", "tokenEnv"),
            explicit_token_env,
            project_root,
        ) as catalog_root:
            resolve_all(
                config,
                config_path.name,
                fmt,
                project_root,
                catalog_root / catalog_dir,
                args.validate,
                apply_config,
            )
    except catalog_source.CatalogError as error:
        raise ResolveError(str(error)) from None


def load_terraform_schema(config, project_root, fmt):
    """The provider schema named by `terraform.schema`, loaded once per run.

    Only Terraform output reads it, so json and yaml runs never touch the
    setting. A relative path is under the project root, like every other path.
    """
    location = alt(config.get("terraform"), {}).get("schema")
    if location is None or fmt not in TERRAFORM_FORMATS:
        return None
    try:
        return terraform.load_schema(location, project_root)
    except terraform.TerraformError as error:
        raise ResolveError(str(error)) from None


def resolve_all(
    config,
    config_name,
    fmt,
    project_root,
    catalog_path,
    validate_only=False,
    apply_config=None,
):
    if not catalog_path.is_dir():
        raise ResolveError(f"catalog directory not found: {catalog_path}")
    groups_path = project_root / setting(config, "groupsPath")
    if not groups_path.is_dir():
        raise ResolveError(f"groups directory not found: {groups_path}")

    reject_endpoint_template(config, "config")

    schema = load_terraform_schema(config, project_root, fmt)
    ctx = (
        config,
        config_name,
        project_root.resolve(),
        catalog_path.resolve(),
        groups_path.resolve(),
        fmt,
        schema,
        validate_only,
        apply_config,
    )
    resolve_environment(ctx)
    if schema is not None and schema.warning():
        print(schema.warning(), file=sys.stderr)


def main(argv=None):
    try:
        run(build_parser().parse_args(argv))
    except ResolveError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
