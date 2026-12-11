"""The registry of resource kinds the resolver knows.

A kind is one entry in KINDS: its `kind:` value, the DIAL Core config section it
is configured under (`resources.<section>` in the consumer config), the
Terraform resource it renders as (none for the json/yaml-only kinds), whether
its catalog documents are selected when the config says nothing, and two
optional hooks:

  validate(doc, where)   kind-specific checks on a merged document, before
                         references are expanded; raises KindError
  prepare(spec)          the spec as it is written, after references are
                         expanded; returns a new spec

and the buckets its documents may use (`metadata.bucket`, see placement
below).

Adding a kind is adding an entry here. The pipeline in resolve.py and the
renderer in terraform.py both read this module and it imports neither, so the
renderer never depends on the pipeline.
"""

import copy
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

__all__ = [
    "API_VERSION",
    "KINDS",
    "Kind",
    "KindError",
    "Reference",
    "Resolved",
    "apply_default_bucket",
    "by_name",
    "by_section",
    "check_placement",
]

API_VERSION = "catalog.dialx.ai/v1alpha1"

MODEL_RESOURCE = "aidial_model"
ROLE_RESOURCE = "aidial_role"
CATALOG_SCHEMA_RESOURCE = "aidial_catalog_schema"
APPLICATION_TYPE_SCHEMA_RESOURCE = "aidial_application_type_schema"
KEY_RESOURCE = "aidial_key"
ROUTE_RESOURCE = "aidial_route"
APPLICATION_RESOURCE = "aidial_application"
TOOLSET_RESOURCE = "aidial_toolset"
INTERCEPTOR_RESOURCE = "aidial_interceptor"
TRANSLATOR_RESOURCE = "aidial_translator"
ALIAS_RESOURCE = "aidial_alias"
ROUTER_RESOURCE = "aidial_router"
POLICY_RESOURCE = "aidial_policy"
POLICY_ASSIGNMENT_RESOURCE = "aidial_policy_assignment"
GLOBAL_SETTINGS_RESOURCE = "aidial_global_settings"
PACKAGE_RESOURCE = "aidial_package"


class KindError(Exception):
    """A document that breaks a kind's own rules."""


@dataclass(frozen=True)
class Reference:
    """A field whose value names a resource of another kind.

    `attribute` is the Terraform attribute (the provider's snake_case name)
    holding one string or a list of strings; `target` is the Kind.name those
    strings may refer to. Terraform output turns a value that names a resolved
    target into a link, see terraform.link_references.
    """

    attribute: str
    target: str
    # For a value shaped `<prefix>/<name>` (an alias's `target_path`): the
    # `(prefix, target kind)` pairs it may start with; `target` is then unused.
    prefixes: tuple = ()

    def locate(self, value):
        """`(target kind, name, prefix)` a string value points at, or None.

        `prefix` is None for a plain reference. A prefixed value that does not
        start with a known prefix, or has nothing after it, points nowhere.
        """
        if not self.prefixes:
            return self.target, value, None
        head, _, rest = value.partition("/")
        target = dict(self.prefixes).get(head)
        return (target, rest, head) if target and rest else None


@dataclass(frozen=True)
class Kind:
    name: str
    section: str
    terraform_resource: str | None
    include_by_default: bool = False
    validate: Callable | None = None
    # `lint(document, where)` lists messages for a document that is usable but
    # suspect. Unlike `validate`, which fails the run, they are reported as
    # schema violations: `validate: warn | error | off` decides what they cost.
    lint: Callable | None = None
    prepare: Callable | None = None
    # `derive(spec, metadata)` returns the spec with the fields Core wants in the
    # body but that follow from the place (a PolicyAssignment's `costObject`).
    # Run after `prepare`; json, yaml and apply carry them, Terraform does not.
    derive: Callable | None = None
    # What this kind's own fields refer to (see Reference).
    references: tuple = ()
    # What other documents' references to this kind match, and what they link
    # to. `link_values(spec, name, metadata)` lists the values that name
    # a document, later ones winning when two documents share one;
    # `link_attribute` is the attribute the link points at.
    link_values: Callable | None = None
    link_attribute: str | None = None
    # Core's REST collection for this kind: `PUT /v1/<collection>/<bucket>/<path>`
    # pushes a document, and `<collection>/<bucket>/<path>` is its name in the
    # admin apply batch (see apply.py).
    collection: str | None = None
    # The buckets `metadata.bucket` may name; the first is the default. None
    # means any bucket, and one is required (see placement below).
    buckets: tuple | None = None
    # How many folders `metadata.path` has before its last segment, as the
    # numbers allowed: `(0,)` is one Core name (the default), `(0, 1)` a name
    # or `<folder>/<name>`, `(1,)` exactly `<folder>/<name>`.
    path_folders: tuple = (0,)
    # A kind with one resource per bucket has this path and no other; it is
    # filled in when `metadata.path` is absent, and Terraform has no `path`.
    fixed_path: str | None = None
    # The whole spec is a JSON Schema, written as `schema = jsonencode(...)`
    # with its keys exactly as given (CatalogSchema, ApplicationTypeSchema).
    schema_spec: bool = False


class Resolved(NamedTuple):
    """One resolved document: what the writers and `apply` work from."""

    kind: Kind
    name: str
    # The expanded `bucket` and `path`, both strings.
    metadata: dict
    spec: Any


# --- Role ------------------------------------------------------------------


def _bad_limit_keys(mapping, allow_unlimited):
    """Keys whose value is not a non-negative integer (or "unlimited")."""
    bad = []
    for key, value in mapping.items():
        # Checked before int: bool is an int subclass in Python, but jq types
        # it as "boolean", which falls through to the catch-all reject.
        if isinstance(value, bool):
            bad.append(key)
        elif isinstance(value, (int, float)):
            if value < 0 or value != int(value):
                bad.append(key)
        elif isinstance(value, str):
            if not allow_unlimited or value != "unlimited":
                bad.append(key)
        else:
            bad.append(key)
    return bad


def _validate_role(document, where):
    """Role content checks.

    Nothing in this pipeline enforces JSON Schema, so an unknown key is caught
    here -- a misspelled `costLimits` would otherwise be accepted and silently
    apply no ceiling at all. `limits` keys are deliberately not checked against
    other documents.
    """
    spec = document.get("spec")
    spec = {} if spec is None or spec is False else spec
    unknown = [
        ".spec." + key for key in sorted(set(spec) - {"limits", "costLimit", "share"})
    ]
    if unknown:
        raise KindError(f"{where}: unknown fields: {', '.join(unknown)}")

    def section(key):
        value = spec.get(key)
        return {} if value is None or value is False else value

    # Limits accept a non-negative integer or "unlimited"; share counters are
    # integers only. Insertion order, matching jq's to_entries.
    bad = [
        f"limits.{model}.{key}"
        for model, values in section("limits").items()
        for key in _bad_limit_keys(values, True)
    ]
    bad += [f"costLimit.{key}" for key in _bad_limit_keys(section("costLimit"), True)]
    bad += [
        f"share.{app}.{key}"
        for app, values in section("share").items()
        for key in _bad_limit_keys(values, False)
    ]
    if bad:
        raise KindError(
            f"{where}: values must be a non-negative integer "
            f'(limits also accept "unlimited"): {", ".join(bad)}'
        )


def _prepare_role(spec):
    """Remove 'unlimited' limit values from a role spec.

    'unlimited' is the implicit default state, so specifying it explicitly is
    noise. A model whose limits were all "unlimited" stays in `limits` as {}.
    Returns a new spec (the input is not mutated).
    """
    spec = copy.deepcopy(spec) if spec else {}
    limits = spec.get("limits") or {}
    spec["limits"] = {
        model_id: {k: v for k, v in values.items() if v != "unlimited"}
        for model_id, values in limits.items()
    }
    return spec


# --- CatalogSchema ---------------------------------------------------------


def _validate_schema_id(document, where):
    """A schema document's `spec` is the JSON Schema; it must carry an `$id`.

    Shared by CatalogSchema (the provider needs it) and ApplicationTypeSchema
    (Core keys these schemas by it).

    A reference such as `@{env.SCHEMA_BASE}/basic` is a string here and expands
    afterwards. Nothing else about the schema is checked.
    """
    spec = document.get("spec")
    schema_id = spec.get("$id") if isinstance(spec, dict) else None
    if not isinstance(schema_id, str) or not schema_id.strip():
        raise KindError(f"{where}: spec.$id must be a non-blank string")


def _lint_application(document, where):
    """What Core 0.50.1 enforces on where an application runs (it answers 400).

    A schema-based application (`application_type_schema_id`, also spelled
    `applicationTypeSchemaId`) has no `endpoint`, `mcp` or `function`; any other
    application has at least one of those or `interfaces`.
    """
    spec = document.get("spec")
    if not isinstance(spec, dict):
        return []

    def given(*keys):
        return [key for key in keys if spec.get(key) is not None]

    schema = given("application_type_schema_id", "applicationTypeSchemaId")
    runs = given("endpoint", "mcp", "function")
    if schema and runs:
        message = (
            f"spec: {schema[0]} cannot be combined with {', '.join(runs)}: "
            "a schema-based application has no endpoint of its own"
        )
        return [message]
    if not schema and not runs and not given("interfaces"):
        message = (
            "spec: set endpoint, mcp, function or interfaces, "
            "or application_type_schema_id"
        )
        return [message]
    return []


def _lint_router(document, where):
    """What Core 0.51.0 enforces on a router (it answers 422)."""
    spec = document.get("spec")
    if not isinstance(spec, dict):
        return []
    messages = []
    if spec.get("decision") is not None and spec.get("mode") != "decision":
        messages.append("spec: decision is only allowed with mode: decision")
    if spec.get("endpoint") is not None:
        messages.append("spec: a router has interfaces, not an endpoint")
    return messages


def _lint_package(document, where):
    """Core 0.51.0 rejects a package with no deployments."""
    spec = document.get("spec")
    if isinstance(spec, dict) and spec.get("deployments") == []:
        return ["spec: deployments must name at least one deployment"]
    return []


def _lint_policy(document, where):
    """What Core 0.51.0 enforces on a policy (it answers 422)."""
    spec = document.get("spec")
    if not isinstance(spec, dict):
        return []
    messages = []
    kind = spec.get("kind")
    if kind == "budget" and spec.get("priority") is None:
        messages.append("spec: a budget needs a priority")
    if kind == "cap" and spec.get("priority") is not None:
        messages.append("spec: a cap has no priority")
    if spec.get("quantity") not in (None, "cost"):
        messages.append("spec: Core 0.51.0 accepts only quantity: cost")
    for key in ("subject", "object"):
        if spec.get(key) in ([], ""):
            messages.append(f"spec: {key} must not be empty")
    messages.extend(_derived_from_path(spec, "id", "costObject"))
    return messages


def _lint_policy_assignment(document, where):
    """An assignment's id is the last part of its path."""
    spec = document.get("spec")
    if not isinstance(spec, dict):
        return []
    return _derived_from_path(spec, "id")


def _derive_policy_assignment(spec, metadata):
    """Core reads an assignment's cost object from the body, not the path.

    It is the folder of `metadata.path`; one given in the spec is kept.
    """
    if not isinstance(spec, dict) or spec.get("costObject") is not None:
        return spec
    return {**spec, "costObject": metadata["path"].split("/")[0]}


def _derived_from_path(spec, *keys):
    return [
        f"spec: {key} is derived from metadata.path and is not written"
        for key in keys
        if spec.get(key) is not None
    ]


# --- references ------------------------------------------------------------


def _schema_link_values(spec, name, metadata):
    """A schema is named by its `$id`, which `catalogSchemaId` repeats."""
    return [spec["$id"]]


def _role_link_values(spec, name, metadata):
    """A role is named by its short document name or by `roles/<bucket>/<path>`.

    Core derives the role's name from its place, but a reference is usually the
    short name, so both match.
    """
    return [name, f"roles/{metadata['bucket']}/{metadata['path']}"]


def _path_link_values(spec, name, metadata):
    """A resource that Core names by its path only."""
    return [metadata["path"]]


def _package_link_values(spec, name, metadata):
    """A package is named in a policy's `object` as `@<path>`, its `reference`."""
    return [f"@{metadata['path']}"]


def _deployment_link_values(spec, name, metadata):
    """A deployment is named by its document name or, as Core does, by its path.

    An alias's `target_path` is `<collection>/<name>` with Core's name, which
    is the path; the document name is also accepted. The path wins.
    """
    return [name, metadata["path"]]


# --- placement -------------------------------------------------------------

# The one bucket Core allows for the kinds the Terraform provider manages.
PLATFORM_BUCKETS = ("platform",)


def apply_default_bucket(kind, metadata):
    """`metadata` with the kind's default bucket filled in, when it has one."""
    if kind.buckets is None or metadata.get("bucket") is not None:
        return metadata
    return {**metadata, "bucket": kind.buckets[0]}


# The characters DIAL Core accepts in one name segment (its 0.49.4 rule for
# `/v1/<collection>/{bucket}/{path}`). A '/' is not among them.
CORE_SEGMENT = re.compile(r"[A-Za-z0-9._%:@\[\]()-]+")


def _bad_path(path, folders=(0,)):
    """Why `path` cannot be a resource path of a kind with `folders`, or None."""
    if not isinstance(path, str) or not path.strip():
        return "must be a non-empty string"
    if re.search(r"[\x00-\x1f\x7f]", path):
        return "must not contain control characters"
    if path.startswith("/") or path.endswith("/"):
        return "must not start or end with '/'"
    segments = path.split("/")
    if "" in segments:
        return "must not have an empty segment"
    if "." in segments or ".." in segments:
        return "must not have a '.' or '..' segment"
    # Core takes each folder and the name as one URL segment: a space or any
    # other character outside CORE_SEGMENT is refused with 400, and so is a '/'
    # in a kind that has no folders.
    if folders == (0,):
        if not CORE_SEGMENT.fullmatch(path):
            return "must be a single Core name: letters, digits and . _ % : @ [ ] ( ) -"
        return None
    if not all(CORE_SEGMENT.fullmatch(segment) for segment in segments):
        return "has a segment that is not a Core name: letters, digits and . _ % : @ [ ] ( ) -"
    if len(segments) - 1 not in folders:
        shapes = (
            "/".join(["<folder>"] * count + ["<name>"]) for count in sorted(folders)
        )
        return f"must be {' or '.join(shapes)}"
    return None


def apply_fixed_path(kind, metadata):
    """`metadata` with a fixed-path kind's path filled in, when it has none."""
    if kind.fixed_path is None or metadata.get("path") is not None:
        return metadata
    return {**metadata, "path": kind.fixed_path}


def check_placement(kind, metadata, where):
    """Fail unless the expanded `metadata` places the document in Core.

    Run after references are expanded, whatever the `validate` setting says: a
    resource without a valid place cannot be written to a Terraform file or
    pushed. Raises KindError naming `where` and the reason.
    """
    bucket = metadata.get("bucket")
    if bucket is None:
        raise KindError(f"{where}: metadata.bucket is required")
    if not isinstance(bucket, str) or not bucket.strip():
        raise KindError(f"{where}: metadata.bucket must be a non-empty string")
    if kind.buckets is not None and bucket not in kind.buckets:
        raise KindError(
            f"{where}: metadata.bucket {bucket!r} is not allowed for "
            f"{kind.name}; allowed: {', '.join(kind.buckets)}"
        )
    path = metadata.get("path")
    if path is None:
        raise KindError(f"{where}: metadata.path is required")
    if kind.fixed_path is not None:
        if path != kind.fixed_path:
            raise KindError(
                f"{where}: metadata.path must be {kind.fixed_path!r} for "
                f"{kind.name}, found {path!r}"
            )
        return
    reason = _bad_path(path, kind.path_folders)
    if reason is not None:
        raise KindError(f"{where}: metadata.path {reason}")


# --- the registry ----------------------------------------------------------

MODEL = Kind(
    name="Model",
    section="models",
    terraform_resource=MODEL_RESOURCE,
    include_by_default=True,
    references=(
        Reference("catalog_schema_id", "CatalogSchema"),
        Reference("user_roles", "Role"),
    ),
    link_values=_deployment_link_values,
    link_attribute="api_name",
    collection="models",
    buckets=PLATFORM_BUCKETS,
)

ROLE = Kind(
    name="Role",
    section="roles",
    terraform_resource=ROLE_RESOURCE,
    validate=_validate_role,
    prepare=_prepare_role,
    link_values=_role_link_values,
    link_attribute="name",
    collection="roles",
    buckets=PLATFORM_BUCKETS,
)

# The resource has no `name` attribute, so there is no `name` default (and a
# configured one is rejected).
CATALOG_SCHEMA = Kind(
    name="CatalogSchema",
    section="catalogSchemas",
    terraform_resource=CATALOG_SCHEMA_RESOURCE,
    validate=_validate_schema_id,
    link_values=_schema_link_values,
    link_attribute="schema_id",
    collection="catalog_schemas",
    buckets=PLATFORM_BUCKETS,
    schema_spec=True,
)

# The provider computes the key's `name`, so there is no `name` default.
KEY = Kind(
    name="Key",
    section="keys",
    terraform_resource=KEY_RESOURCE,
    references=(Reference("roles", "Role"), Reference("role", "Role")),
    collection="keys",
    buckets=PLATFORM_BUCKETS,
)

ROUTE = Kind(
    name="Route",
    section="routes",
    terraform_resource=ROUTE_RESOURCE,
    references=(Reference("user_roles", "Role"),),
    collection="routes",
    buckets=PLATFORM_BUCKETS,
)

# Provider 0.3.0 has a resource for each of the next five kinds. Their
# documents are kept as given: no defaults, no schema, and the registry's only
# hooks are references. The provider computes `name`, so it is never written.
APPLICATION = Kind(
    name="Application",
    section="applications",
    terraform_resource=APPLICATION_RESOURCE,
    lint=_lint_application,
    references=(
        Reference("catalog_schema_id", "CatalogSchema"),
        Reference("application_type_schema_id", "ApplicationTypeSchema"),
        Reference("user_roles", "Role"),
    ),
    link_values=_deployment_link_values,
    link_attribute="api_name",
    collection="applications",
)

TOOLSET = Kind(
    name="ToolSet",
    section="toolsets",
    terraform_resource=TOOLSET_RESOURCE,
    references=(
        Reference("catalog_schema_id", "CatalogSchema"),
        Reference("user_roles", "Role"),
    ),
    link_values=_deployment_link_values,
    link_attribute="api_name",
    collection="toolsets",
)

# The provider allows only the platform bucket for an interceptor.
INTERCEPTOR = Kind(
    name="Interceptor",
    section="interceptors",
    terraform_resource=INTERCEPTOR_RESOURCE,
    references=(
        Reference("catalog_schema_id", "CatalogSchema"),
        Reference("user_roles", "Role"),
    ),
    collection="interceptors",
    buckets=PLATFORM_BUCKETS,
)

# The provider allows only the platform bucket for a translator.
TRANSLATOR = Kind(
    name="Translator",
    section="translators",
    terraform_resource=TRANSLATOR_RESOURCE,
    collection="translators",
    buckets=PLATFORM_BUCKETS,
)

# A router is a deployment that forwards requests to other deployments or
# decides where they go (Core 0.51.0, preview). The provider takes interfaces,
# never an endpoint, and only the platform bucket.
ROUTER = Kind(
    name="Router",
    section="routers",
    terraform_resource=ROUTER_RESOURCE,
    lint=_lint_router,
    references=(
        Reference("catalog_schema_id", "CatalogSchema"),
        Reference("application_type_schema_id", "ApplicationTypeSchema"),
        Reference("user_roles", "Role"),
    ),
    link_values=_deployment_link_values,
    link_attribute="api_name",
    collection="routers",
    buckets=PLATFORM_BUCKETS,
)

# A package names deployments for spending policies (Core 0.51.0, preview). A
# policy lists it as `@<path>`, which the provider exposes as `reference`.
PACKAGE = Kind(
    name="Package",
    section="packages",
    terraform_resource=PACKAGE_RESOURCE,
    lint=_lint_package,
    link_values=_package_link_values,
    link_attribute="reference",
    collection="packages",
    buckets=PLATFORM_BUCKETS,
)

# A spending policy (Core 0.51.0, preview): `<name>` is organization-wide,
# `<costObject>/<name>` belongs to a cost object. Its `object` may list a
# package as `@<path>`.
POLICY = Kind(
    name="Policy",
    section="policies",
    terraform_resource=POLICY_RESOURCE,
    lint=_lint_policy,
    references=(Reference("object", "Package"),),
    link_values=_deployment_link_values,
    link_attribute="path",
    collection="policies",
    buckets=PLATFORM_BUCKETS,
    path_folders=(0, 1),
)

# Attaches a policy to subjects: `<costObject>/<id>`. `policy` is a policy's
# path, and a cap's `attached_to` is another assignment's path.
POLICY_ASSIGNMENT = Kind(
    name="PolicyAssignment",
    section="policyAssignments",
    terraform_resource=POLICY_ASSIGNMENT_RESOURCE,
    lint=_lint_policy_assignment,
    derive=_derive_policy_assignment,
    references=(
        Reference("policy", "Policy"),
        Reference("attached_to", "PolicyAssignment"),
    ),
    link_values=_path_link_values,
    link_attribute="path",
    collection="policy_assignments",
    buckets=PLATFORM_BUCKETS,
    path_folders=(1,),
)

# The settings of one bucket (Core 0.51.0, preview). The path is always
# `global`, and the provider resource has no `path`.
GLOBAL_SETTINGS = Kind(
    name="GlobalSettings",
    section="globalSettings",
    terraform_resource=GLOBAL_SETTINGS_RESOURCE,
    collection="settings",
    buckets=PLATFORM_BUCKETS,
    fixed_path="global",
)

# An alias points a name at a model, application, toolset or router (`target_path`,
# `<collection>/<name>`). The provider takes it as a plain string, so a link is
# a template around the target's `api_name`.
ALIAS = Kind(
    name="Alias",
    section="aliases",
    terraform_resource=ALIAS_RESOURCE,
    references=(
        Reference("user_roles", "Role"),
        Reference(
            "target_path",
            "",
            prefixes=(
                ("models", "Model"),
                ("applications", "Application"),
                ("toolsets", "ToolSet"),
                ("routers", "Router"),
            ),
        ),
    ),
    collection="aliases",
    buckets=("platform", "public"),
)

# Core's admin manifest calls this kind `Schema`; renamed to avoid confusion
# with CatalogSchema. Like CatalogSchema, the resource has no `name` attribute.
APPLICATION_TYPE_SCHEMA = Kind(
    name="ApplicationTypeSchema",
    section="applicationTypeSchemas",
    terraform_resource=APPLICATION_TYPE_SCHEMA_RESOURCE,
    validate=_validate_schema_id,
    link_values=_schema_link_values,
    link_attribute="schema_id",
    collection="schemas",
    buckets=PLATFORM_BUCKETS,
    schema_spec=True,
)

KINDS = (
    MODEL,
    ROLE,
    CATALOG_SCHEMA,
    KEY,
    ROUTE,
    APPLICATION,
    TOOLSET,
    INTERCEPTOR,
    TRANSLATOR,
    APPLICATION_TYPE_SCHEMA,
    ROUTER,
    PACKAGE,
    POLICY,
    POLICY_ASSIGNMENT,
    GLOBAL_SETTINGS,
    ALIAS,
)


def by_name(name):
    """The kind whose `kind:` value is `name`, or None."""
    return next((kind for kind in KINDS if kind.name == name), None)


def by_section(section):
    """The kind configured under `resources.<section>`, or None."""
    return next((kind for kind in KINDS if kind.section == section), None)
