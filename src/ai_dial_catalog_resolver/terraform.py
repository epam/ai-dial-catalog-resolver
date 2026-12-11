"""Render a resolved resource spec (a model, a role, ...) as Terraform.

Two output formats share one attribute mapping:

  .tf        native HCL           resource "aidial_model" "<label>" { ... }
  .tf.json   Terraform's JSON     {"resource": {"aidial_model": {"<label>": {...}}}}

Both are Terraform configuration syntax; the JSON form is the documented
machine-friendly equivalent, so a consumer picks whichever its tooling reads.

Two attributes -- bucket and path -- have no counterpart in a resource spec.
They are the document's own `metadata`, written as given. The resource type is
the kind's (`Kind.terraform_resource`), and `name` is never written: the
provider computes it, because DIAL Core derives it from the path.

Which keys are renamed, and which values are data to pass through, is decided
by name (OPAQUE and friends below) unless the config also names a
provider schema (`terraform.schema`, from `terraform providers schema -json`).
Then the schema decides for every key it describes and the name rules answer
only for the keys it does not know. See ProviderSchema and load_schema.
"""

import json
import pathlib
import re
import tempfile
from dataclasses import dataclass

from . import catalog_source, kinds

__all__ = [
    "LinkContext",
    "ProviderSchema",
    "TerraformError",
    "TerraformRef",
    "TerraformTemplate",
    "build_link_index",
    "check_no_cycles",
    "flatten_alias_target",
    "load_schema",
    "render",
    "resource_label",
    "to_snake_keys",
]


class TerraformError(Exception):
    """Raised for a terraform block the renderer cannot act on."""


# The provider release this renderer is built and tested against. The test
# fixture is its schema export (tests/refresh_provider_schema.sh), and a test
# keeps this constant in step with tests/fixtures/provider-schema.meta.json.
PROVIDER_SOURCE = "epam/aidial"
PROVIDER_VERSION = "0.3.10"
MODEL_RESOURCE = kinds.MODEL_RESOURCE
ROLE_RESOURCE = kinds.ROLE_RESOURCE


# Containers whose keys are *data*, not field names: feature flags, header
# names, arbitrary request defaults, extra data of an upstream. The key itself
# is still converted, but the contents are passed through untouched.
OPAQUE = {"features", "defaults", "defaultHeaders", "extraData", "secretExtraData"}

# `interfaces` is one level opaque: its own keys are provider identifiers
# (data, e.g. `anthropicMessages`) and stay exactly as given, but each
# provider's value is an ordinary config object -- `baseUrl` is a real field,
# not data, so it still becomes `base_url` like `limits.maxPromptTokens` does.
ONE_LEVEL_OPAQUE = {"interfaces"}

# A conditional price's branches are typed `dynamic` by the provider (they nest
# without a bound), yet hold the rate's own fields (`rate`, `test`, `ifTrue`...).
CONDITIONAL_PRICE_KEYS = {"if_true", "if_false"}

# spec.type is free-form lowercase in the catalog; the provider takes an enum.
TYPE_ENUM = {
    "chat": "CHAT",
    "completion": "COMPLETION",
    "embedding": "EMBEDDING",
    "moderation": "MODERATION",
    "transcription": "TRANSCRIPTION",
}

_CAMEL_BOUNDARY = re.compile(r"(?<!^)(?=[A-Z])")
_LABEL_ILLEGAL = re.compile(r"[^0-9A-Za-z_]+")
_IDENTIFIER_PATTERN = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def camel_to_snake(name):
    return _CAMEL_BOUNDARY.sub("_", name).lower()


def _needs_quoting(key):
    """Check if a key needs to be quoted in HCL.

    Keys must be quoted if they don't match the identifier pattern
    (letters, digits, underscores, starting with letter or underscore).
    Keys with dots, colons, hyphens, etc. need quoting.
    """
    return not _IDENTIFIER_PATTERN.match(key)


def to_snake_keys(value, attributes=None, unknown=None, path=""):
    """Convert field names to snake_case, leaving OPAQUE containers' contents alone.

    With `attributes` (a provider schema resource's attribute map) the schema
    decides, key by key, the output name and whether the contents are data or
    nested fields; keys it does not describe fall back to the name-based rules
    and their paths are added to `unknown`. Without it only those rules apply.
    """
    if attributes is not None and isinstance(value, dict):
        return _schema_object(
            value, attributes, path, unknown if unknown is not None else set()
        )
    if isinstance(value, dict):
        return {
            camel_to_snake(key): _fallback_value(key, item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [to_snake_keys(item) for item in value]
    return value


def _fallback_value(key, item):
    """The name-based rule for one value: OPAQUE, one level opaque, or ordinary."""
    if key in OPAQUE:
        return item
    if key in ONE_LEVEL_OPAQUE:
        return _convert_below_opaque_keys(item)
    return to_snake_keys(item)


def _convert_below_opaque_keys(value):
    """Keep a ONE_LEVEL_OPAQUE container's own keys literal; convert from there down.

    `interfaces`' keys are provider identifiers and must not be touched, but
    each provider's config is ordinary field names, so it goes through the
    normal `to_snake_keys` recursion.
    """
    if isinstance(value, dict):
        return {key: to_snake_keys(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_convert_below_opaque_keys(item) for item in value]
    return value


# --- provider schema ---------------------------------------------------------
#
# `terraform providers schema -json` describes the resource the renderer writes:
# its attribute names (already snake_case, spelled as the provider wants them)
# and their types. That is enough to decide, per key, the output name and
# whether the value is data to pass through or nested fields to convert, so the
# name sets above only answer for keys the schema does not know.

_URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


class ProviderSchema:
    """A loaded provider schema export, and what it could not describe in a run."""

    def __init__(self, document, source):
        self.source = source
        self.unknown = set()
        self._resources = {}
        for provider, body in document["provider_schemas"].items():
            resources = (body or {}).get("resource_schemas") or {}
            for resource_type, resource in resources.items():
                block = (resource or {}).get("block") or {}
                attributes = block.get("attributes") or {}
                self._resources.setdefault(resource_type, []).append(
                    (provider, attributes)
                )

    def attributes_for(self, resource_type):
        """The attribute map of `resource_type`, from `resource_schemas` only."""
        found = self._resources.get(resource_type, [])
        where = catalog_source.mask_url(self.source)
        if not found:
            raise TerraformError(
                f"terraform.schema {where} has no resource {resource_type!r}"
            )
        if len(found) > 1:
            providers = ", ".join(provider for provider, _ in found)
            raise TerraformError(
                f"terraform.schema {where} defines resource {resource_type!r} "
                f"in several providers: {providers}"
            )
        return found[0][1]

    def warning(self):
        """One line naming every path the schema did not describe, or None."""
        if not self.unknown:
            return None
        return (
            f"warning: terraform.schema {catalog_source.mask_url(self.source)} "
            f"does not describe: {', '.join(sorted(self.unknown))}"
        )


def load_schema(location, base_dir):
    """Load a provider schema export from a local path or an HTTPS URL.

    A relative path is resolved from `base_dir`. A schema the config names but
    that cannot be used is an error; there is no fallback to the built-in rules.
    """
    if not isinstance(location, str) or not location.strip():
        raise TerraformError("terraform.schema must be a non-empty string")
    location = location.strip()
    where = catalog_source.mask_url(location)

    if _URL_SCHEME.match(location):
        scheme = location.split("://", 1)[0].lower()
        if scheme not in catalog_source.SECURE_SCHEMES:
            raise TerraformError(
                f"terraform.schema {where}: only HTTPS is supported for a URL"
            )
        raw = _download(location)
    else:
        path = pathlib.Path(location)
        if not path.is_absolute():
            path = pathlib.Path(base_dir) / path
        where = str(path)
        try:
            raw = path.read_bytes()
        except OSError as error:
            raise TerraformError(
                f"cannot read terraform.schema {path}: {error.strerror or error}"
            ) from None

    try:
        document = json.loads(raw)
    except ValueError:
        raise TerraformError(f"terraform.schema {where} is not valid JSON") from None
    if not isinstance(document, dict) or not isinstance(
        document.get("provider_schemas"), dict
    ):
        raise TerraformError(
            f"terraform.schema {where} is not a provider schema export "
            "(no provider_schemas)"
        )
    version = str(document.get("format_version", "1"))
    if version.split(".")[0] != "1":
        raise TerraformError(
            f"terraform.schema {where} has unsupported format_version {version}"
        )
    return ProviderSchema(document, location if _URL_SCHEME.match(location) else where)


def _download(url):
    """The body of `url`, through the catalog's HTTPS download."""
    with tempfile.TemporaryDirectory() as directory:
        target = pathlib.Path(directory) / "schema.json"
        try:
            catalog_source.download(url, None, target)
        except catalog_source.CatalogError as error:
            raise TerraformError(str(error)) from None
        return target.read_bytes()


def _typed_attributes(types):
    """Wrap an `["object", {name: type}]` type's fields as schema attributes."""
    return {name: {"type": type_} for name, type_ in types.items()}


def _attribute_kind(attribute):
    """Reduce a schema attribute to how its value is treated.

    Returns `(kind, attributes)`: "data" (pass through unchanged), "object"
    (convert the fields against `attributes`) or "keyed" (a map: keys are data,
    each value is an object).
    """
    nested = attribute.get("nested_type")
    if nested is not None:
        kind = "keyed" if nested.get("nesting_mode") == "map" else "object"
        return kind, nested.get("attributes") or {}
    return _type_kind(attribute.get("type"))


def _type_kind(type_):
    if isinstance(type_, list) and len(type_) > 1:
        head, inner = type_[0], type_[1]
        if head == "object" and isinstance(inner, dict):
            return "object", _typed_attributes(inner)
        if head == "map":
            kind, attributes = _type_kind(inner)
            return ("keyed", attributes) if kind == "object" else ("data", None)
        if head in ("list", "set"):
            kind, attributes = _type_kind(inner)
            return ("object", attributes) if kind == "object" else ("data", None)
    # string/number/bool, sets of primitives, and `dynamic`: values are data
    return "data", None


def _schema_object(value, attributes, path, unknown):
    converted = {}
    for key, item in value.items():
        name = key if key in attributes else camel_to_snake(key)
        here = f"{path}.{key}" if path else key
        attribute = attributes.get(name)
        if attribute is None:
            unknown.add(here)
            converted[name] = _fallback_value(key, item)
            continue
        kind, nested = _attribute_kind(attribute)
        if name in CONDITIONAL_PRICE_KEYS:
            # `dynamic` in the schema, but a nested rate: same field names as
            # the rate around it, so they convert like any other field.
            converted[name] = to_snake_keys(item)
            continue
        converted[name] = _schema_value(item, kind, nested, here, unknown)
    return converted


def _schema_value(value, kind, attributes, path, unknown):
    if isinstance(value, list):
        return [_schema_value(item, kind, attributes, path, unknown) for item in value]
    if kind == "data" or not isinstance(value, dict):
        return value
    if kind == "keyed":
        return {
            key: _schema_value(item, "object", attributes, path, unknown)
            for key, item in value.items()
        }
    return _schema_object(value, attributes, path, unknown)


def _convert_spec(spec, schema, resource_type):
    if schema is None:
        return to_snake_keys(spec)
    return to_snake_keys(
        spec, schema.attributes_for(resource_type), schema.unknown, resource_type
    )


def resource_label(model_id):
    """A Terraform resource label derived from the model id.

    The model id is the resolved filename and therefore unique within an
    environment, so labels cannot collide -- unlike spec.overrideName, which
    an `openai.*` model and its `dial.*` twin share.
    """
    label = _LABEL_ILLEGAL.sub("_", model_id).strip("_")
    # A label must start with a letter or underscore, never a digit.
    return label if not label[:1].isdigit() else f"_{label}"


# --- HCL emitter -----------------------------------------------------------


class JsonEncodeValue:
    """Wrapper for values that should be rendered with jsonencode() in HCL."""

    def __init__(self, value):
        self.value = value


class TerraformRef:
    """A link to another resource's attribute, e.g. `aidial_role.user.name`.

    HCL writes the expression bare; Terraform JSON has no bare expressions, so
    it writes the same expression as a `${...}` string.
    """

    def __init__(self, expression):
        self.expression = expression


class TerraformTemplate:
    """A string with one link inside it: `"models/${aidial_model.gpt.api_name}"`.

    The provider takes an alias's `target_path` as a plain string, so the link
    is an interpolation. HCL and Terraform JSON spell it the same way.
    """

    def __init__(self, prefix, expression):
        self.prefix = prefix
        self.expression = expression

    def text(self):
        return f"{self.prefix}${{{self.expression}}}"


@dataclass(frozen=True)
class LinkTarget:
    """A resolved resource that another document's reference may link to."""

    kind: str
    name: str
    expression: str


class LinkContext:
    """What linking needs for one run: the index, and the links made so far."""

    def __init__(self, index):
        # {target kind name: {value a reference holds: LinkTarget}}
        self.index = index
        # {(kind name, document name): {(kind name, document name), ...}}
        self.edges = {}


def build_link_index(documents):
    """Index every resolved resource by the values that name it.

    Args:
        documents: the run's resolved `(kind, name, metadata, spec)` entries

    The label and resource type are the ones the target's own file uses, so a
    link always points at a resource that exists. A kind lists its values
    weakest first; a stronger one replaces a weaker one from another document.
    """
    entries = []
    for kind, name, metadata, spec in documents:
        if kind.link_values is None or kind.terraform_resource is None:
            continue
        values = kind.link_values(spec or {}, name, metadata)
        expression = ".".join(
            (kind.terraform_resource, resource_label(name), kind.link_attribute)
        )
        entries.append((kind.name, values, LinkTarget(kind.name, name, expression)))

    index = {}
    for rank in range(max((len(values) for _, values, _ in entries), default=0)):
        for kind_name, values, target in entries:
            if rank < len(values) and isinstance(values[rank], str):
                index.setdefault(kind_name, {})[values[rank]] = target
    return index


def link_references(body, kind, resource_id, links):
    """Replace each reference value that names a resolved resource with a link.

    Runs on the converted body, so `Reference.attribute` is the provider's
    name. A value with no match is left as the string it was: the target may be
    managed elsewhere.
    """
    source = (kind.name, resource_id)

    def link(value, reference):
        found = reference.locate(value) if isinstance(value, str) else None
        if found is None:
            return value
        target_kind, key, prefix = found
        target = links.index.get(target_kind, {}).get(key)
        if target is None:
            return value
        links.edges.setdefault(source, set()).add((target.kind, target.name))
        if prefix is None:
            return TerraformRef(target.expression)
        return TerraformTemplate(f"{prefix}/", target.expression)

    for reference in kind.references:
        value = body.get(reference.attribute)
        if isinstance(value, list):
            body[reference.attribute] = [link(item, reference) for item in value]
        elif isinstance(value, str):
            body[reference.attribute] = link(value, reference)


def check_no_cycles(links):
    """Fail when resources link to one another in a circle.

    Terraform would refuse such a plan; failing here names the resources and
    keeps a half-written output directory out of the picture.
    """
    done = set()

    def visit(node, path):
        if node in path:
            circle = path[path.index(node) :] + [node]
            raise TerraformError(
                "references form a cycle: "
                + " -> ".join(f"{kind} '{name}'" for kind, name in circle)
            )
        if node in done:
            return
        for target in sorted(links.edges.get(node, ())):
            visit(target, path + [node])
        done.add(node)

    for node in sorted(links.edges):
        visit(node, [])


def _unwrap_json_encode(value):
    """Recursively convert JsonEncodeValue instances for .tf.json serialization.

    In .tf.json format (Terraform's JSON syntax), values wrapped in jsonencode()
    are stringified to JSON. This matches Terraform's semantics where jsonencode()
    in JSON syntax expects a string argument that it will parse as JSON.
    """
    if isinstance(value, TerraformRef):
        return "${" + value.expression + "}"
    if isinstance(value, TerraformTemplate):
        return value.text()
    if isinstance(value, JsonEncodeValue):
        # Stringify the wrapped value to JSON, so Terraform can later pass it to jsonencode()
        return json.dumps(value.value, ensure_ascii=False, separators=(",", ": "))
    if isinstance(value, dict):
        return {k: _unwrap_json_encode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unwrap_json_encode(item) for item in value]
    return value


def _quote(text, escape_interpolation=False):
    """Quote a string for HCL.

    String values keep "${" and "%{" as written, so Terraform evaluates them
    (as it already does in .tf.json); `$${` and `%%{` are Terraform's own
    spelling of a literal. Attribute keys are identifiers, not templates, so
    they pass `escape_interpolation` to stay literal.
    """
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    if escape_interpolation:
        escaped = escaped.replace("${", "$${").replace("%{", "%%{")
    return '"' + escaped + '"'


def _hcl(value, depth):
    pad = "  " * depth
    if isinstance(value, JsonEncodeValue):
        # Render jsonencode(value)
        inner = _hcl(value.value, depth)
        return f"jsonencode({inner})"
    if isinstance(value, TerraformRef):
        return value.expression
    if isinstance(value, TerraformTemplate):
        return f'"{value.text()}"'
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, (int, float)):
        return json.dumps(value)
    if isinstance(value, list):
        if not value:
            return "[]"
        items = "\n".join(f"{pad}  {_hcl(item, depth + 1)}," for item in value)
        return f"[\n{items}\n{pad}]"
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{\n" + _attributes(value, depth + 1) + f"\n{pad}}}"
    raise TerraformError(f"cannot render {type(value).__name__} as HCL")


def _attributes(mapping, depth):
    """Render `key = value` lines the way `terraform fmt` would.

    fmt aligns `=` across *runs* of consecutive single-line attributes; an
    attribute whose value spans lines gets no padding and breaks the run.
    Matching that exactly means generated files are already canonical, so a
    `terraform fmt` in CI produces no diff churn against committed output.

    Keys with special characters (dots, colons, hyphens, etc.) are quoted.
    """
    pad = "  " * depth
    lines = []
    run = []

    def flush():
        if not run:
            return
        width = max(len(key) for key, _ in run)
        lines.extend(f"{pad}{key.ljust(width)} = {text}" for key, text in run)
        run.clear()

    for key, value in mapping.items():
        text = _hcl(value, depth)
        # Quote keys that contain special characters
        quoted_key = (
            _quote(key, escape_interpolation=True) if _needs_quoting(key) else key
        )
        if "\n" in text:
            flush()
            lines.append(f"{pad}{quoted_key} = {text}")
        else:
            run.append((quoted_key, text))
    flush()
    return "\n".join(lines)


# --- attribute assembly ----------------------------------------------------


def _model_body(body, resource_id):
    """spec.type is free-form lowercase in the catalog; the provider takes an enum."""
    if isinstance(body.get("type"), str):
        given = body["type"]
        if given.lower() not in TYPE_ENUM:
            raise TerraformError(f"{resource_id}: unknown spec.type {given!r}")
        body["type"] = TYPE_ENUM[given.lower()]


def _derived_body(body, resource_id):
    """Core derives a policy's or assignment's `id` and cost object from its path."""
    for key in ("id", "cost_object"):
        body.pop(key, None)


def _role_body(body, resource_id):
    """Wrap each model's limits and each application's share counters so they
    render as jsonencode({...}) in HCL: the provider takes both as maps of
    JSON-encoded strings."""
    for key in ("limits", "share"):
        if isinstance(body.get(key), dict):
            body[key] = {
                name: JsonEncodeValue(value) for name, value in body[key].items()
            }


def _flatten_auth_type(upstreams):
    """Core 0.50 writes an upstream's `authType` as `{type, headerName}`.

    The provider has two attributes for it, `auth_type` and `auth_header_name`.
    A plain string (`authType: BEARER`, the pre-0.50 spelling) is already the
    first and is left alone. Runs on the unconverted spec so the schema path
    sees the provider's own names.
    """
    if not isinstance(upstreams, list):
        return upstreams
    flattened = []
    for upstream in upstreams:
        auth = upstream.get("authType") if isinstance(upstream, dict) else None
        if isinstance(auth, dict):
            upstream = {k: v for k, v in upstream.items() if k != "authType"}
            if auth.get("type") is not None:
                upstream["authType"] = auth["type"]
            if auth.get("headerName") is not None:
                upstream["authHeaderName"] = auth["headerName"]
        flattened.append(upstream)
    return flattened


# Provider 0.3.0 takes these as rate objects (`rate`, or `test`/`if_true`/`if_false`).
RATE_PRICES = ("prompt", "completion", "cacheRead", "cacheWrite")


def _wrap_rates(pricing):
    """A price given as a scalar becomes `{rate: <price>}`; objects and null stay."""
    if not isinstance(pricing, dict):
        return pricing
    return {
        key: {"rate": value}
        if key in RATE_PRICES and value is not None and not isinstance(value, dict)
        else value
        for key, value in pricing.items()
    }


def flatten_alias_target(spec, resource_id=None):
    """Core writes an alias's target as `target: {path}`; the provider has `target_path`.

    With a `resource_id`, a target holding anything but `path` (Core also has
    `id` and `version`, which the provider cannot express) is an error rather
    than a silent drop.
    """
    target = spec.get("target") if isinstance(spec, dict) else None
    if not isinstance(target, dict):
        return spec
    extra = sorted(set(target) - {"path"})
    if extra and resource_id is not None:
        raise TerraformError(
            f"{resource_id}: spec.target.{extra[0]} has no Terraform attribute; "
            "only spec.target.path can be written"
        )
    flattened = {key: value for key, value in spec.items() if key != "target"}
    if target.get("path") is not None:
        flattened["targetPath"] = target["path"]
    return flattened


def _prepare_spec(spec, kind=None, resource_id=None):
    """The spec reshaped where Core's JSON and the provider's attributes differ."""
    if kind is not None and kind.name == "Alias":
        spec = flatten_alias_target(spec, resource_id)
    if kind is not None and kind.name == "Model" and isinstance(spec, dict):
        # Core's `provider` is the provider's `provider_name` (0.3.3).
        spec = {("providerName" if k == "provider" else k): v for k, v in spec.items()}
    if isinstance(spec, dict) and "upstreams" in spec:
        spec = {**spec, "upstreams": _flatten_auth_type(spec["upstreams"])}
    if isinstance(spec, dict) and "pricing" in spec:
        spec = {**spec, "pricing": _wrap_rates(spec["pricing"])}
    return spec


# What each kind does to the converted spec before it is written, by Kind.name.
_BODY_HOOKS = {
    "Model": _model_body,
    "Role": _role_body,
    "Policy": _derived_body,
    "PolicyAssignment": _derived_body,
}


def build_attributes(
    spec,
    resource_id,
    metadata,
    schema=None,
    kind=kinds.MODEL,
    links=None,
):
    """The full attribute map for one resource, meta fields first."""
    attributes = {"bucket": metadata["bucket"]}
    if kind.fixed_path is None:
        attributes["path"] = metadata["path"]

    if kind.schema_spec:
        # The spec is the JSON Schema: written whole, its keys (`$id`, property
        # names) exactly as given, so neither the name rules nor the provider
        # schema get to convert them.
        attributes["schema"] = JsonEncodeValue(spec)
        return attributes

    body = _convert_spec(
        _prepare_spec(spec, kind, resource_id), schema, kind.terraform_resource
    )
    # The provider computes `name`, so one in the spec is not written.
    body.pop("name", None)

    hook = _BODY_HOOKS.get(kind.name)
    if hook is not None:
        hook(body, resource_id)
    if links is not None:
        link_references(body, kind, resource_id, links)

    attributes.update(body)
    return attributes


def render(
    spec,
    resource_id,
    metadata,
    as_json=False,
    kind=kinds.MODEL,
    schema=None,
    links=None,
):
    """Render one resource as a Terraform resource, in HCL or Terraform JSON.

    Args:
        spec: The resource specification
        resource_id: The unique identifier for the resource (its document name)
        metadata: The document's expanded `bucket` and `path`
        as_json: If True, render as Terraform JSON format; otherwise as HCL
        kind: The resource's kinds.Kind; supplies the resource type and body rules
        schema: Optional ProviderSchema; when given, its attributes for the
                resource type decide key names and pass-through
        links: Optional LinkContext; when given, references to other resolved
                resources are written as links
    """
    resource_type = kind.terraform_resource
    label = resource_label(resource_id)
    attributes = build_attributes(
        spec or {}, resource_id, metadata, schema, kind, links
    )

    if as_json:
        # For JSON format, unwrap JsonEncodeValue since JSON doesn't have a jsonencode() function
        unwrapped_attributes = _unwrap_json_encode(attributes)
        document = {"resource": {resource_type: {label: unwrapped_attributes}}}
        return json.dumps(document, indent=2, ensure_ascii=False) + "\n"

    return (
        f'resource "{resource_type}" "{label}" {{\n'
        + _attributes(attributes, 1)
        + "\n}\n"
    )
