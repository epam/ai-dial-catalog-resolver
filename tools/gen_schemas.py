#!/usr/bin/env python3
"""Generate the authoring-document JSON Schemas in schemas/.

    tools/gen_schemas.py --core-version 0.49.4

Takes the `Model`, `Role`, `Key`, `Route`, `Application`, `ToolSet`,
`Interceptor`, `Translator`, `Alias`, `Router` and `Package` (Core's
`PolicyPackage`) definitions of one DIAL Core
OpenAPI document, applies overlay/overlay.json, relaxes the result for the
resolver's pipeline and writes `schemas/<kind>.json`, `schemas/group.json` and
`schemas/meta.json` (which records the Core version). It prints the properties
added, removed and changed compared with the files already there, so a Core bump
can be reviewed. Dev-only: the image ships the output, not this script.

What the generator does to a Core definition:

  * overlay `defs` replace same-named definitions (Core's OpenAPI is wrong or
    too loose for some of them) and the kind's `required` is the overlay's alone;
    a kind's overlay `properties` add properties its Core definition lacks;
  * `features`, `defaults`, `defaultHeaders`, `extraData` and `secretExtraData`
    become plain open objects at every depth, the keys the Terraform renderer
    also treats as data;
  * every property value also accepts `null` (a pending delete), and a scalar
    also accepts an `@{...}` reference string, because validation runs on the
    merged document before references are expanded;
  * objects are not closed: Core ignores unknown properties, so does the schema.

The envelope's `metadata` (where the resource lives in Core) is not a Core
definition, so it is written here, from the registry's per-kind bucket rule: a
kind that allows one bucket gets `enum: [that bucket]` (a reference is also
accepted, since it expands later) and `path` is required. A Group fragment
gets the same properties with nothing required, as it only patches documents.
"""

import argparse
import json
import pathlib
import sys
import urllib.request

from ai_dial_catalog_resolver import kinds

ROOT = pathlib.Path(__file__).resolve().parent.parent
PKG = ROOT / "src" / "ai_dial_catalog_resolver"
SCHEMAS = PKG / "schemas"
OVERLAY = ROOT / "overlay" / "overlay.json"
CACHE = ROOT / "tests" / ".cache"
OPENAPI_URL = "https://raw.githubusercontent.com/epam/ai-dial-core/{version}/docs/open_api_core.yaml"

DRAFT = "https://json-schema.org/draft/2020-12/schema"
API_VERSION = "catalog.dialx.ai/v1alpha1"
# The authoring kinds that take their spec from a Core definition.
CORE_KINDS = (
    "Model",
    "Role",
    "Key",
    "Route",
    "Application",
    "ToolSet",
    "Interceptor",
    "Translator",
    "Alias",
    "Router",
    "Package",
    "Policy",
    "PolicyAssignment",
    "GlobalSettings",
)
# The Core definition behind a kind whose name differs from it.
DEFINITIONS = {"Package": "PolicyPackage"}
OPEN_KEYS = {"features", "defaults", "defaultHeaders", "extraData", "secretExtraData"}
SCALARS = {"string", "integer", "number", "boolean"}
# Annotations that say nothing about the shape a document must have.
DROPPED = {
    "writeOnly",
    "readOnly",
    "format",
    "nullable",
    "example",
    "examples",
    "xml",
    "discriminator",
    "deprecated",
}
REFERENCE = {"type": "string", "pattern": "@\\{"}
PREFIX = "#/components/schemas/"


def load_openapi(version, path=None):
    """The parsed Core OpenAPI document: from `path`, the test cache, or GitHub."""
    from ruamel.yaml import YAML

    if path is None:
        path = CACHE / f"core-openapi-{version}.yaml"
        if not path.exists():
            with urllib.request.urlopen(
                OPENAPI_URL.format(version=version), timeout=60
            ) as response:
                CACHE.mkdir(exist_ok=True)
                path.write_bytes(response.read())
    return YAML(typ="safe").load(pathlib.Path(path).read_text(encoding="utf-8"))


def rewrite_refs(node):
    """Point `#/components/schemas/X` at `#/$defs/X` and drop annotation keys."""
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key in DROPPED and not isinstance(value, dict):
                continue
            if key == "$ref" and isinstance(value, str) and value.startswith(PREFIX):
                value = "#/$defs/" + value[len(PREFIX) :]
            out[key] = rewrite_refs(value)
        return out
    if isinstance(node, list):
        return [rewrite_refs(item) for item in node]
    return node


def refs_of(node, found):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                found.add(value.rsplit("/", 1)[-1])
            else:
                refs_of(value, found)
    elif isinstance(node, list):
        for item in node:
            refs_of(item, found)


def reachable(defs, roots):
    seen = set()
    todo = list(roots)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        found = set()
        refs_of(defs[name], found)
        todo.extend(found)
    return seen


def is_scalar(node, defs):
    """True when a schema describes (or may describe) a scalar value."""
    if not isinstance(node, dict):
        return False
    if "$ref" in node:
        target = defs.get(node["$ref"].rsplit("/", 1)[-1])
        return target is not None and is_scalar(target, defs)
    kind = node.get("type")
    if kind in SCALARS or (isinstance(kind, list) and SCALARS & set(kind)):
        return True
    if "enum" in node or "const" in node:
        return True
    return any(
        is_scalar(branch, defs)
        for key in ("anyOf", "oneOf")
        for branch in node.get(key, [])
    )


def takes_any_string(node):
    """True for a plain `type: string`, which already accepts a reference."""
    return node.get("type") == "string" and not (
        {"enum", "const", "pattern", "minLength", "maxLength"} & node.keys()
    )


def relax(node, defs, *, nullable):
    """`node`, also accepting a reference string (scalars) and `null` (values)."""
    extras = []
    if is_scalar(node, defs) and not takes_any_string(node):
        extras.append(dict(REFERENCE))
    if nullable:
        extras.append({"type": "null"})
    return {"anyOf": [node, *extras]} if extras else node


def transform(node, defs):
    """Open the pass-through keys and relax every value, depth first."""
    if isinstance(node, list):
        return [transform(item, defs) for item in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "properties" and isinstance(value, dict):
            out[key] = {
                name: (
                    {"type": "object"}
                    if name in OPEN_KEYS
                    else relax(transform(sub, defs), defs, nullable=True)
                )
                for name, sub in value.items()
            }
        elif key == "additionalProperties" and isinstance(value, dict) and value:
            out[key] = relax(transform(value, defs), defs, nullable=True)
        elif key == "items" and isinstance(value, dict):
            out[key] = relax(transform(value, defs), defs, nullable=False)
        else:
            out[key] = transform(value, defs)
    return out


def spec_definition(kind, defs, overlay):
    """Apply the overlay's `required` for one kind on top of its Core definition."""
    entry = overlay["kinds"][kind]
    spec = dict(defs[DEFINITIONS.get(kind, kind)])
    spec.pop("required", None)
    if entry.get("properties"):
        extra = rewrite_refs(entry["properties"])
        spec["properties"] = {**spec.get("properties", {}), **extra}
    if entry["required"]:
        spec["required"] = list(entry["required"])
    if entry.get("anyOf"):
        spec["anyOf"] = entry["anyOf"]
    return spec


def metadata_node(kind):
    """The schema of `metadata`: `kind`'s bucket rule, or an open one for Group."""
    rule = kinds.by_name(kind)
    if rule is None:
        return {
            "type": "object",
            "properties": {
                # null is a pending delete, as everywhere in a fragment
                "bucket": {"type": ["string", "null"]},
                "path": {"type": ["string", "null"], "minLength": 1},
            },
        }
    bucket = {"type": "string", "minLength": 1}
    path = {"type": "string", "minLength": 1}
    required = ["path"]
    if rule.fixed_path is not None:
        path = {"anyOf": [{"enum": [rule.fixed_path]}, REFERENCE]}
        required = []
    if rule.buckets is not None:
        bucket = {"anyOf": [{"enum": list(rule.buckets)}, REFERENCE]}
    else:
        required = ["bucket", "path"]
    return {
        "type": "object",
        "required": required,
        "properties": {"bucket": bucket, "path": path},
    }


def envelope(kind, spec_node, defs):
    metadata = metadata_node(kind)
    required = ["apiVersion", "kind", "name"]
    if kind != "Group":
        required.append("metadata")
    return {
        "$schema": DRAFT,
        "title": f"DIAL {kind} document",
        "type": "object",
        "required": required,
        "properties": {
            "apiVersion": {"const": API_VERSION},
            "kind": {"const": kind},
            "name": {"type": "string", "minLength": 1},
            "labels": {"type": "object", "additionalProperties": {"type": "string"}},
            "metadata": metadata,
            "spec": spec_node,
        },
        "additionalProperties": False,
        **({"$defs": defs} if defs else {}),
    }


def generate(openapi, overlay, core_version):
    """The files to write, as `{filename: text}`."""
    components = rewrite_refs(openapi["components"]["schemas"])
    for name, replacement in overlay["defs"].items():
        components[name] = rewrite_refs(replacement)

    files = {}
    for kind in CORE_KINDS:
        definition = DEFINITIONS.get(kind, kind)
        if definition not in components:
            raise SystemExit(f"Core {core_version} has no {definition} definition")
        working = {
            **components,
            definition: spec_definition(kind, components, overlay),
        }
        spec = transform(working[definition], working)
        names = reachable(working, [definition]) - {definition}
        defs = {name: transform(working[name], working) for name in sorted(names)}
        # Opening the pass-through keys can orphan definitions (Features).
        used = reachable({**defs, "": spec}, [""]) - {""}
        files[f"{kind.lower()}.json"] = envelope(
            kind, spec, {name: defs[name] for name in sorted(used)}
        )

    files["group.json"] = envelope("Group", {"type": "object"}, {})
    files["group.json"]["description"] = (
        "A group fragment: the envelope is checked, `metadata` and `spec` are merged "
        "into documents of the kind the rule names and are not checked here."
    )
    return {
        name: json.dumps(document, indent=2) + "\n" for name, document in files.items()
    } | {
        "meta.json": json.dumps(
            {
                "coreVersion": core_version,
                "source": f"https://github.com/epam/ai-dial-core/blob/{core_version}/docs/open_api_core.yaml",
            },
            indent=2,
        )
        + "\n"
    }


def properties(document):
    """Flat `{definition.property: compact schema}` of a generated schema."""
    flat = {}
    for name, node in {
        "spec": document.get("properties", {}).get("spec", {}),
        **document.get("$defs", {}),
    }.items():
        for prop, sub in (node.get("properties") or {}).items():
            flat[f"{name}.{prop}"] = json.dumps(sub, sort_keys=True)
        if "required" in node:
            flat[f"{name}!required"] = json.dumps(node["required"])
    return flat


def report(old_files, new_files):
    """Lines describing what a regeneration adds, removes and changes."""
    lines = []
    for filename in sorted(new_files):
        if not filename.endswith(".json") or filename == "meta.json":
            continue
        old = (
            properties(json.loads(old_files[filename])) if filename in old_files else {}
        )
        new = properties(json.loads(new_files[filename]))
        for key in sorted(new.keys() - old.keys()):
            lines.append(f"{filename}: added {key}")
        for key in sorted(old.keys() - new.keys()):
            lines.append(f"{filename}: removed {key}")
        for key in sorted(k for k in new.keys() & old.keys() if new[k] != old[k]):
            lines.append(f"{filename}: changed {key}")
    return lines


def read_existing(directory):
    return {
        path.name: path.read_text(encoding="utf-8") for path in directory.glob("*.json")
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--core-version", required=True, metavar="X.Y.Z")
    parser.add_argument("--openapi", metavar="PATH", help="a local OpenAPI document")
    parser.add_argument("--output", default=str(SCHEMAS), metavar="DIR")
    args = parser.parse_args(argv)

    output = pathlib.Path(args.output)
    openapi = load_openapi(args.core_version, args.openapi)
    overlay = json.loads(OVERLAY.read_text(encoding="utf-8"))
    new_files = generate(openapi, overlay, args.core_version)
    old_files = read_existing(output)

    output.mkdir(parents=True, exist_ok=True)
    for filename, text in new_files.items():
        (output / filename).write_text(text, encoding="utf-8")

    lines = report(old_files, new_files)
    print(f"Core {args.core_version}: wrote {len(new_files)} files to {output}")
    print("\n".join(lines) if lines else "no property changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
