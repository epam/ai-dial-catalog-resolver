"""The authoring-document schemas: generated files, checks and the pins around them.

The generator is exercised on a small synthetic OpenAPI document; the committed
files are compared with a regeneration from the real Core document (skipped when
that cannot be fetched).
"""

import importlib.util
import json
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PKG = ROOT / "src" / "ai_dial_catalog_resolver"

from ai_dial_catalog_resolver import schemas

API = "catalog.dialx.ai/v1alpha1"
SPEC = importlib.util.spec_from_file_location(
    "gen_schemas", ROOT / "tools/gen_schemas.py"
)
gen = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen)
OVERLAY = json.loads((ROOT / "overlay/overlay.json").read_text())


def document(kind, spec=None, **extra):
    return {
        "apiVersion": API,
        "kind": kind,
        "name": "x",
        "metadata": {"path": "x"},
        "spec": spec or {},
        **extra,
    }


KIND_OF = {
    "model": "Model",
    "role": "Role",
    "key": "Key",
    "route": "Route",
    "application": "Application",
    "toolset": "ToolSet",
    "interceptor": "Interceptor",
    "translator": "Translator",
    "alias": "Alias",
    "router": "Router",
    "package": "Package",
    "policy": "Policy",
    "policyassignment": "PolicyAssignment",
    "globalsettings": "GlobalSettings",
    "group": "Group",
}


def model(**spec):
    return document("Model", {"type": "chat", **spec})


# --- the checks ---------------------------------------------------------------


@pytest.mark.parametrize(
    "doc",
    [
        model(),
        model(displayName="A", endpoint="", maxRetryAttempts=3),
        model(displayName={"en": "A"}, pricing={"unit": "token", "prompt": "0.1"}),
        document("Role", {"limits": {"m": {"minute": 5, "day": "unlimited"}}}),
        document("Key", {"key": "k", "project": "p", "roles": ["r"]}),
        document("Key", {"key": "k", "project": "p", "role": "r"}),
        document("Route", {"paths": ["/x"], "upstreams": [{"endpoint": "http://u"}]}),
        document("Group", {"anything": ["goes", {"here": 1}], "typo": True}),
        model(upstreams=[{"authType": {"type": "CUSTOM_HEADER", "headerName": "X"}}]),
        model(upstreams=[{"authType": "BEARER"}]),
        document("Route", {"upstreams": [{"authType": {"type": "API_KEY"}}]}),
        # Core 0.51.0
        model(type="transcription", analyticsSecured=True),
        model(type="moderation"),
        document("Interceptor", {"endpoint": "http://i", "analyticsSecured": True}),
        document(
            "ToolSet",
            {"analyticsSecured": False},
            metadata={"bucket": "b", "path": "x"},
        ),
        document(
            "Application",
            {
                "analyticsSecured": True,
                "resourceDependencies": [
                    {
                        "kind": "dial.resourceLink",
                        "link_id": "l",
                        "target": {"url": "files/x"},
                        "access": ["READ"],
                    }
                ],
            },
            metadata={"bucket": "b", "path": "x"},
        ),
        document(
            "Key",
            {
                "key": "k",
                "project": "p",
                "roles": ["r"],
                "budget": {"costObject": "ORG", "policy": "p"},
            },
        ),
        document(
            "Alias",
            {
                "presentAs": "router",
                "analyticsSecured": True,
                "target": {"path": "routers/r"},
            },
        ),
    ],
)
def test_valid_documents(doc):
    assert schemas.check(doc["kind"].lower(), doc) == []


def test_wrong_kind_does_not_validate():
    assert schemas.check("model", document("Role"))


def test_every_schema_requires_the_envelope():
    for name in schemas.NAMES:
        messages = schemas.check(name, {})
        assert any("apiVersion" in m for m in messages), name


def test_api_version_is_fixed():
    doc = model()
    doc["apiVersion"] = "models.dialx.ai/v1alpha1"
    assert any("apiVersion" in m for m in schemas.check("model", doc))


def test_unknown_top_level_field_is_rejected():
    assert schemas.check("model", model() | {"metadata": {}})


@pytest.mark.parametrize("name", schemas.NAMES)
def test_labels_must_be_strings(name):
    doc = document(KIND_OF[name]) | {"labels": {"tier": 3}}
    messages = schemas.check(name, doc)
    assert any(m.startswith("labels.tier") for m in messages), messages


def test_missing_required_property_names_it():
    messages = schemas.check("model", document("Model", {"displayName": "A"}))
    assert messages == ["spec: 'type' is a required property"]


def test_key_needs_a_role():
    messages = schemas.check("key", document("Key", {"key": "k", "project": "p"}))
    assert len(messages) == 1 and messages[0].startswith("spec:")


def test_unknown_property_is_tolerated():
    assert schemas.check("model", model(dislayName="typo")) == []


def test_pass_through_keys_are_open_at_any_depth():
    doc = model(
        features={"tools_supported": True, "invented": {"a": 1}},
        defaults={"max_tokens": 5},
        defaultHeaders={"X": "y"},
        upstreams=[{"endpoint": "e", "extraData": {"any": ["thing"]}}],
        interfaces={"anthropicMessages": {"features": {"x": 1}, "defaults": {"y": 2}}},
    )
    assert schemas.check("model", doc) == []


def test_pass_through_keys_must_still_be_mappings():
    assert schemas.check("model", model(features=[1]))


@pytest.mark.parametrize(
    "spec",
    [
        {"maxRetryAttempts": "@{env.RETRIES}"},
        {"forwardAuthToken": "@{env.FWD}"},
        {"userRoles": ["@{env.ROLE}"]},
        {"endpoint": None, "responsesEndpoint": None, "upstreams": None},
    ],
)
def test_references_and_null_are_tolerated(spec):
    assert schemas.check("model", model(**spec)) == []


def test_wrong_scalar_type_reports_the_expected_type():
    messages = schemas.check("model", model(maxRetryAttempts="three"))
    assert messages == ["spec.maxRetryAttempts: 'three' is not of type 'integer'"]


def test_unknown_model_type_is_rejected():
    assert schemas.check("model", model(type="bogus"))


def test_role_limits_reject_negative_and_unknown_words():
    assert schemas.check("role", document("Role", {"limits": {"m": {"day": -1}}}))
    assert schemas.check("role", document("Role", {"limits": {"m": {"day": "lots"}}}))


def test_group_spec_is_not_checked_but_must_be_a_mapping():
    assert schemas.check("group", document("Group", {"anything": 1})) == []
    assert schemas.check("group", document("Group") | {"spec": [1]})


def test_name_for_maps_kinds_to_schemas():
    assert schemas.name_for("Model") == "model"
    assert schemas.name_for("ToolSet") == "toolset"
    assert schemas.name_for("CatalogSchema") is None


def test_dumps_is_the_committed_file():
    for name in schemas.NAMES:
        assert json.loads(schemas.dumps(name)) == json.loads(
            (PKG / f"schemas/{name}.json").read_text()
        )


# --- the generator ------------------------------------------------------------


def openapi(**defs):
    base = {
        "Model": {
            "type": "object",
            "properties": {
                "type": {"$ref": "#/components/schemas/ModelType"},
                "endpoint": {"type": "string"},
                "limit": {"type": "integer", "format": "int32"},
                "features": {"$ref": "#/components/schemas/Features"},
                "tags": {"type": "array", "items": {"type": "integer"}},
                "key": {"type": "string", "writeOnly": True},
            },
        },
        "ModelType": {"type": "string", "enum": ["CHAT"]},
        "Features": {"type": "object", "properties": {"a": {"type": "boolean"}}},
        "Role": {"type": "object", "properties": {"name": {"type": "string"}}},
        "Key": {"type": "object", "properties": {"key": {"type": "string"}}},
        "Route": {"type": "object", "properties": {"paths": {"type": "array"}}},
        "Application": {
            "type": "object",
            "properties": {"endpoint": {"type": "string"}},
        },
        "ToolSet": {"type": "object", "properties": {"endpoint": {"type": "string"}}},
        "Interceptor": {
            "type": "object",
            "properties": {"endpoint": {"type": "string"}},
        },
        "Translator": {"type": "object", "properties": {"baseUrl": {"type": "string"}}},
        "Alias": {"type": "object", "properties": {"presentAs": {"type": "string"}}},
        "Router": {"type": "object", "properties": {"mode": {"type": "string"}}},
        "Policy": {"type": "object", "properties": {"kind": {"type": "string"}}},
        "PolicyAssignment": {
            "type": "object",
            "properties": {"policy": {"type": "string"}},
        },
        "GlobalSettings": {
            "type": "object",
            "properties": {"globalInterceptors": {"type": "array"}},
        },
        "PolicyPackage": {
            "type": "object",
            "properties": {"deployments": {"type": "array"}},
        },
    }
    return {"components": {"schemas": {**base, **defs}}}


@pytest.fixture(scope="module")
def generated():
    files = gen.generate(openapi(), OVERLAY, "9.9.9")
    return {name: json.loads(text) for name, text in files.items()}


def test_generator_writes_every_schema_and_the_pin(generated):
    assert set(generated) == {
        *(f"{name}.json" for name in schemas.NAMES),
        "meta.json",
    }
    assert generated["meta.json"]["coreVersion"] == "9.9.9"


def test_generator_overlay_replaces_definitions_and_owns_required(generated):
    model_schema = generated["model.json"]
    assert model_schema["$defs"]["ModelType"]["enum"] == [
        "chat",
        "completion",
        "embedding",
        "moderation",
        "transcription",
    ]
    assert model_schema["properties"]["spec"]["required"] == ["type"]
    assert "required" not in generated["role.json"]["properties"]["spec"]


def test_generator_opens_pass_through_keys_and_prunes_what_they_orphan(generated):
    model_schema = generated["model.json"]
    assert model_schema["properties"]["spec"]["properties"]["features"] == {
        "type": "object"
    }
    assert "Features" not in model_schema["$defs"]


def test_generator_relaxes_values(generated):
    props = generated["model.json"]["properties"]["spec"]["properties"]
    reference = {"type": "string", "pattern": "@\\{"}
    assert props["limit"] == {
        "anyOf": [{"type": "integer"}, reference, {"type": "null"}]
    }
    # A plain string already accepts a reference, so it only gains `null`.
    assert props["endpoint"] == {"anyOf": [{"type": "string"}, {"type": "null"}]}
    assert props["tags"]["anyOf"][0]["items"] == {
        "anyOf": [{"type": "integer"}, reference]
    }
    assert "writeOnly" not in json.dumps(props["key"])
    assert "format" not in json.dumps(props["limit"])


def test_generator_does_not_close_objects(generated):
    assert "additionalProperties" not in generated["model.json"]["properties"]["spec"]


def test_generator_group_checks_the_envelope_only(generated):
    assert generated["group.json"]["properties"]["spec"] == {"type": "object"}


def test_report_lists_added_removed_and_changed_properties():
    old = gen.generate(openapi(), OVERLAY, "1.0.0")
    newer = openapi()
    props = newer["components"]["schemas"]["Model"]["properties"]
    del props["tags"]
    props["added"] = {"type": "string"}
    props["limit"] = {"type": "string"}
    lines = gen.report(old, gen.generate(newer, OVERLAY, "1.1.0"))
    assert "model.json: added spec.added" in lines
    assert "model.json: removed spec.tags" in lines
    assert "model.json: changed spec.limit" in lines


# --- pins and drift -----------------------------------------------------------


def test_core_version_matches_the_dev_stack():
    compose = (ROOT / "dial-core/docker-compose.yml").read_text()
    assert (
        re.search(r"epam/ai-dial-core:(\S+)", compose).group(1) == schemas.CORE_VERSION
    )


def test_committed_schemas_match_a_regeneration():
    try:
        document_ = gen.load_openapi(schemas.CORE_VERSION)
    except OSError as error:
        pytest.skip(f"Core OpenAPI {schemas.CORE_VERSION} unavailable: {error}")
    expected = gen.generate(document_, OVERLAY, schemas.CORE_VERSION)
    committed = gen.read_existing(PKG / "schemas")
    assert committed == expected, "run tools/gen_schemas.py --core-version " + (
        schemas.CORE_VERSION
    )


# --- metadata -----------------------------------------------------------------

PLATFORM_KINDS = (
    "Model",
    "Role",
    "Key",
    "Route",
    "Interceptor",
    "Translator",
    "Router",
    "Package",
)
VALID_SPECS = {
    "Interceptor": {"endpoint": "http://i"},
    "Translator": {
        "baseUrl": "http://t",
        "in": "openaiChatCompletions",
        "out": "openaiChatCompletions",
    },
    "Model": {"type": "chat"},
    "Role": {},
    "Key": {"key": "k", "project": "p", "roles": ["r"]},
    "Route": {"paths": ["/x"], "upstreams": [{"endpoint": "http://u"}]},
    "Router": {},
    "Package": {"deployments": ["m"]},
}


@pytest.mark.parametrize("kind", PLATFORM_KINDS)
def test_metadata_with_a_path_is_required(kind):
    doc = document(kind, VALID_SPECS[kind])
    assert schemas.check(kind.lower(), doc) == []
    del doc["metadata"]
    assert any("metadata" in message for message in schemas.check(kind.lower(), doc))
    doc["metadata"] = {"bucket": "platform"}
    assert any("path" in message for message in schemas.check(kind.lower(), doc))


@pytest.mark.parametrize("kind", PLATFORM_KINDS)
def test_only_the_platform_bucket_or_a_reference_is_accepted(kind):
    spec = VALID_SPECS[kind]
    for bucket, ok in (("platform", True), ("@{env.B}", True), ("other", False)):
        doc = document(kind, spec, metadata={"bucket": bucket, "path": "x"})
        assert (schemas.check(kind.lower(), doc) == []) is ok, bucket


def test_group_metadata_is_open_and_requires_nothing():
    for metadata in ({}, {"path": "m/@{name}"}, {"bucket": "b", "path": None}):
        doc = document("Group", metadata=metadata)
        assert schemas.check("group", doc) == []
    assert schemas.check("group", document("Group", metadata="x"))


def test_schemas_agree_with_the_registry_bucket_rules():
    from ai_dial_catalog_resolver import kinds

    for name in PLATFORM_KINDS:
        node = json.loads((PKG / f"schemas/{name.lower()}.json").read_text())
        metadata = node["properties"]["metadata"]
        assert "metadata" in node["required"]
        allowed = next(
            branch["enum"]
            for branch in metadata["properties"]["bucket"]["anyOf"]
            if "enum" in branch
        )
        assert tuple(allowed) == kinds.by_name(name).buckets
        assert metadata["required"] == ["path"]


def test_unknown_auth_type_is_reported():
    doc = model(upstreams=[{"authType": {"type": "BASIC"}}])
    assert schemas.check("model", doc) != []


# --- the Application, ToolSet, Interceptor, Translator and Alias schemas --------

ALIAS_SPEC = {"presentAs": "model", "target": {"path": "models/m"}}


def test_every_registry_kind_has_a_schema():
    from ai_dial_catalog_resolver import kinds

    # A schema kind's spec is itself a JSON Schema, checked by its own hook.
    exempt = {"CatalogSchema", "ApplicationTypeSchema"}
    missing = [
        kind.name
        for kind in kinds.KINDS
        if kind.name not in exempt and schemas.name_for(kind.name) is None
    ]
    assert missing == []


@pytest.mark.parametrize(
    ("kind", "spec", "missing"),
    [
        ("Interceptor", {}, "endpoint"),
        ("Translator", {"baseUrl": "u", "out": "openaiEmbeddings"}, "in"),
        (
            "Translator",
            {"in": "openaiEmbeddings", "out": "openaiEmbeddings"},
            "baseUrl",
        ),
        ("Alias", {"target": {"path": "p"}}, "presentAs"),
        ("Alias", {"presentAs": "model"}, "target"),
    ],
)
def test_required_properties_are_named(kind, spec, missing):
    messages = schemas.check(kind.lower(), document(kind, spec))
    assert messages == [f"spec: '{missing}' is a required property"]


@pytest.mark.parametrize("kind", ["Application", "ToolSet"])
def test_application_and_toolset_need_nothing_in_spec(kind):
    doc = document(kind, metadata={"bucket": "public", "path": "x"})
    assert schemas.check(kind.lower(), doc) == []


@pytest.mark.parametrize("kind", ["Application", "ToolSet"])
def test_application_and_toolset_need_a_bucket(kind):
    assert any("bucket" in m for m in schemas.check(kind.lower(), document(kind)))


def test_alias_target_needs_a_path_but_may_carry_more():
    doc = document("Alias", {"presentAs": "model", "target": {"id": "x"}})
    assert schemas.check("alias", doc) == ["spec.target: 'path' is a required property"]
    doc = document("Alias", {"presentAs": "model", "target": {"path": "p", "id": "x"}})
    assert schemas.check("alias", doc) == []


@pytest.mark.parametrize(
    ("bucket", "ok"), [("platform", True), ("public", True), ("other", False)]
)
def test_alias_accepts_platform_and_public(bucket, ok):
    doc = document("Alias", ALIAS_SPEC, metadata={"bucket": bucket, "path": "x"})
    assert (schemas.check("alias", doc) == []) is ok


def test_interceptor_is_platform_only():
    doc = document(
        "Interceptor", {"endpoint": "u"}, metadata={"bucket": "public", "path": "x"}
    )
    assert schemas.check("interceptor", doc)


def _snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


@pytest.mark.parametrize(
    ("kind", "resource"),
    [
        ("Model", "aidial_model"),
        ("Key", "aidial_key"),
        ("Application", "aidial_application"),
        ("ToolSet", "aidial_toolset"),
        ("Interceptor", "aidial_interceptor"),
        ("Translator", "aidial_translator"),
        ("Alias", "aidial_alias"),
        ("Router", "aidial_router"),
        ("Package", "aidial_package"),
        ("Policy", "aidial_policy"),
        ("PolicyAssignment", "aidial_policy_assignment"),
        ("GlobalSettings", "aidial_global_settings"),
    ],
)
def test_schema_requires_what_the_provider_requires(kind, resource):
    provider = json.loads((ROOT / "tests/fixtures/provider-schema.json").read_text())
    block = next(
        resources[resource]["block"]
        for source in provider["provider_schemas"].values()
        for resources in [source["resource_schemas"]]
        if resource in resources
    )
    # `bucket` and `path` come from `metadata`; Alias's `target_path` from `target.path`.
    wanted = {
        name
        for name, attribute in block["attributes"].items()
        if attribute.get("required") and name not in {"bucket", "path"}
    }
    required = json.loads((PKG / f"schemas/{kind.lower()}.json").read_text())[
        "properties"
    ]["spec"].get("required", [])
    have = {_snake(name) for name in required} | (
        {"target_path"} if "target" in required else set()
    )
    assert wanted <= have, (kind, wanted - have)


def test_application_schema_checks_external_services_in_both_spellings():
    import jsonschema

    schema = json.loads((PKG / "schemas/application.json").read_text())
    spec = schema["properties"]["spec"]

    def errors(value):
        wrapped = {**spec, "$defs": schema["$defs"]}
        return list(jsonschema.Draft202012Validator(wrapped).iter_errors(value))

    camel = {
        "a": {"displayName": "A", "authSettings": {"authenticationType": "API_KEY"}}
    }
    snake = {
        "a": {"display_name": "A", "auth_settings": {"authentication_type": "NONE"}}
    }
    assert not errors({"externalServices": camel, "allowUserExternalServices": True})
    assert not errors({"external_services": snake})
    discovery = {"a": {"authSettings": {"authenticationType": "OAUTH"}}}
    discovery["a"]["authSettings"]["discoveryUrl"] = "https://idp.example"
    assert not errors({"externalServices": discovery})  # Core 0.50.9
    discovery["a"]["authSettings"]["discoveryUrl"] = 5
    assert errors({"externalServices": discovery})
    assert errors({"externalServices": ["a"]})
    assert errors({"allowUserExternalServices": "no"})
    bad = {"a": {"authSettings": {"authenticationType": "BAD"}}}
    assert errors({"externalServices": bad})
