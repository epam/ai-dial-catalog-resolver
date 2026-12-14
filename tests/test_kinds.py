"""The kind registry: lookups, per-kind defaults and the Role hooks."""

import pytest

from ai_dial_catalog_resolver import kinds


def test_lookup_by_kind_and_by_section():
    assert kinds.by_name("Model") is kinds.MODEL
    assert kinds.by_name("Role") is kinds.ROLE
    assert kinds.by_section("models") is kinds.MODEL
    assert kinds.by_section("roles") is kinds.ROLE


@pytest.mark.parametrize("name", ["model", "Modle", "Group", "", None])
def test_unknown_kind_is_not_found(name):
    assert kinds.by_name(name) is None


def test_unknown_section_is_not_found():
    assert kinds.by_section("modles") is None


def test_model_entry():
    model = kinds.MODEL
    assert (model.section, model.terraform_resource) == ("models", "aidial_model")
    assert model.include_by_default


def test_role_entry():
    role = kinds.ROLE
    assert (role.section, role.terraform_resource) == ("roles", "aidial_role")
    assert not role.include_by_default


def test_only_model_is_selected_by_default():
    assert [kind.name for kind in kinds.KINDS if kind.include_by_default] == ["Model"]


def test_only_one_api_version_exists():
    assert kinds.API_VERSION == "catalog.dialx.ai/v1alpha1"
    assert not hasattr(kinds, "LEGACY_API_VERSION")
    assert not hasattr(kinds, "accepted_api_versions")


def test_role_validate_rejects_unknown_spec_fields():
    with pytest.raises(kinds.KindError, match=r"\.spec\.costLimits"):
        kinds.ROLE.validate({"spec": {"costLimits": {}}}, "Role 'r'")


def test_role_validate_does_not_check_limit_keys_against_anything():
    kinds.ROLE.validate({"spec": {"limits": {"no.such.model": {"minute": 1}}}}, "r")


def test_role_prepare_drops_unlimited_and_keeps_the_model():
    spec = {
        "limits": {"m": {"minute": 1, "day": "unlimited"}, "n": {"day": "unlimited"}}
    }
    assert kinds.ROLE.prepare(spec) == {"limits": {"m": {"minute": 1}, "n": {}}}
    assert spec["limits"]["m"]["day"] == "unlimited", "input is not mutated"


def test_catalog_schema_entry():
    schema = kinds.CATALOG_SCHEMA
    assert kinds.by_section("catalogSchemas") is schema
    assert kinds.by_name("CatalogSchema") is schema
    assert (schema.section, schema.terraform_resource) == (
        "catalogSchemas",
        "aidial_catalog_schema",
    )
    assert not schema.include_by_default


@pytest.mark.parametrize(
    "spec",
    [None, {}, {"type": "object"}, {"$id": ""}, {"$id": "  "}, {"$id": 7}, ["$id"]],
)
def test_catalog_schema_needs_a_non_blank_id(spec):
    with pytest.raises(kinds.KindError, match=r"CatalogSchema 'basic'.*\$id"):
        kinds.CATALOG_SCHEMA.validate({"spec": spec}, "CatalogSchema 'basic'")


@pytest.mark.parametrize("schema_id", ["https://x/basic", "@{env.SCHEMA_BASE}/basic"])
def test_catalog_schema_accepts_an_id_or_a_reference(schema_id):
    kinds.CATALOG_SCHEMA.validate({"spec": {"$id": schema_id}}, "CatalogSchema 'basic'")


def test_key_entry():
    key = kinds.KEY
    assert kinds.by_section("keys") is key and kinds.by_name("Key") is key
    assert key.terraform_resource == "aidial_key"
    assert not key.include_by_default


def test_route_entry():
    route = kinds.ROUTE
    assert kinds.by_section("routes") is route and kinds.by_name("Route") is route
    assert route.terraform_resource == "aidial_route"
    assert not route.include_by_default


CORE_ONLY = {
    "Application": "applications",
    "ToolSet": "toolsets",
    "Interceptor": "interceptors",
    "Translator": "translators",
    "Router": "routers",
    "Package": "packages",
    "Policy": "policies",
    "PolicyAssignment": "policyAssignments",
    "GlobalSettings": "globalSettings",
}


RESOURCES = {
    "Application": "aidial_application",
    "ToolSet": "aidial_toolset",
    "Interceptor": "aidial_interceptor",
    "Translator": "aidial_translator",
    "Alias": "aidial_alias",
    "Router": "aidial_router",
    "Package": "aidial_package",
    "Policy": "aidial_policy",
    "PolicyAssignment": "aidial_policy_assignment",
    "GlobalSettings": "aidial_global_settings",
}


@pytest.mark.parametrize(("name", "section"), {**CORE_ONLY, "Alias": "aliases"}.items())
def test_core_kinds_have_a_terraform_resource(name, section):
    kind = kinds.by_name(name)
    assert kinds.by_section(section) is kind
    assert kind.terraform_resource == RESOURCES[name]
    assert not kind.include_by_default


def test_bucket_rules_of_the_new_kinds():
    assert kinds.INTERCEPTOR.buckets == ("platform",)
    assert kinds.TRANSLATOR.buckets == ("platform",)
    assert kinds.ALIAS.buckets == ("platform", "public")
    assert kinds.APPLICATION.buckets is None and kinds.TOOLSET.buckets is None


def test_application_type_schema_entry():
    kind = kinds.APPLICATION_TYPE_SCHEMA
    assert kinds.by_section("applicationTypeSchemas") is kind
    assert kind.terraform_resource == "aidial_application_type_schema"
    # like CatalogSchema, the resource has no `name` attribute
    assert kind.schema_spec and kinds.CATALOG_SCHEMA.schema_spec
    assert not kind.include_by_default


def test_application_type_schema_needs_an_id():
    kind = kinds.APPLICATION_TYPE_SCHEMA
    kind.validate({"spec": {"$id": "https://x/y"}}, "ApplicationTypeSchema 'a'")
    for spec in (None, {}, {"$id": " "}, {"$id": 3}):
        with pytest.raises(kinds.KindError, match=r"ApplicationTypeSchema 'a'.*\$id"):
            kind.validate({"spec": spec}, "ApplicationTypeSchema 'a'")


# --- references ------------------------------------------------------------


def _references(kind):
    return {(ref.attribute, ref.target) for ref in kind.references}


def test_reference_registry():
    assert _references(kinds.MODEL) == {
        ("catalog_schema_id", "CatalogSchema"),
        ("user_roles", "Role"),
    }
    assert _references(kinds.ROUTE) == {("user_roles", "Role")}
    assert _references(kinds.KEY) == {("roles", "Role"), ("role", "Role")}


def test_kinds_that_link_to_nothing_have_no_references():
    # A Role's `limits` keys and `grantedKeys` stay plain, and a schema points
    # at no one.
    for kind in (kinds.ROLE, kinds.CATALOG_SCHEMA, kinds.TRANSLATOR):
        assert kind.references == ()


def test_new_kind_references():
    assert _references(kinds.APPLICATION) == {
        ("catalog_schema_id", "CatalogSchema"),
        ("application_type_schema_id", "ApplicationTypeSchema"),
        ("user_roles", "Role"),
    }
    assert ("user_roles", "Role") in _references(kinds.TOOLSET)
    assert ("user_roles", "Role") in _references(kinds.INTERCEPTOR)
    assert ("user_roles", "Role") in _references(kinds.ALIAS)


def test_alias_target_path_reference():
    (ref,) = (r for r in kinds.ALIAS.references if r.attribute == "target_path")
    assert ref.locate("models/gpt") == ("Model", "gpt", "models")
    assert ref.locate("applications/a/b") == ("Application", "a/b", "applications")
    assert ref.locate("toolsets/t") == ("ToolSet", "t", "toolsets")
    for value in ("gpt", "models/", "other/x", ""):
        assert ref.locate(value) is None


def test_deployments_are_named_by_document_name_or_path():
    placed = {"bucket": "platform", "path": "gpt"}
    for kind in (kinds.MODEL, kinds.APPLICATION, kinds.TOOLSET):
        assert kind.link_attribute == "api_name"
        assert kind.link_values({}, "alpha.gpt", placed) == ["alpha.gpt", "gpt"]


def test_every_reference_target_can_be_linked_to():
    for kind in kinds.KINDS:
        for ref in kind.references:
            for name in [target for _, target in ref.prefixes] or [ref.target]:
                target = kinds.by_name(name)
                assert target.link_values is not None
                assert target.link_attribute


def test_link_targets():
    assert kinds.CATALOG_SCHEMA.link_attribute == "schema_id"
    assert kinds.ROLE.link_attribute == "name"
    assert kinds.CATALOG_SCHEMA.link_values({"$id": "u"}, "basic", None) == ["u"]
    placed = {"bucket": "platform", "path": "user"}
    assert kinds.ROLE.link_values({}, "user", placed) == [
        "user",
        "roles/platform/user",
    ]


PLATFORM = ("Model", "Role", "CatalogSchema", "Key", "Route", "ApplicationTypeSchema")


@pytest.mark.parametrize("name", PLATFORM)
def test_platform_kinds_allow_only_the_platform_bucket(name):
    assert kinds.by_name(name).buckets == ("platform",)


@pytest.mark.parametrize("name", ["Application", "ToolSet"])
def test_application_and_toolset_take_any_bucket(name):
    assert kinds.by_name(name).buckets is None


def test_default_bucket_is_filled_in_for_platform_kinds():
    assert kinds.apply_default_bucket(kinds.MODEL, {"path": "m"}) == {
        "path": "m",
        "bucket": "platform",
    }
    given = {"path": "m", "bucket": "platform"}
    assert kinds.apply_default_bucket(kinds.MODEL, given) is given


def test_core_only_kinds_get_no_default_bucket():
    assert kinds.apply_default_bucket(kinds.APPLICATION, {"path": "a"}) == {"path": "a"}


def test_check_placement_accepts_a_core_name():
    kinds.check_placement(
        kinds.MODEL, {"bucket": "platform", "path": "gpt-5.6_luna:v2"}, "Model 'm'"
    )


@pytest.mark.parametrize(
    ("metadata", "match"),
    [
        ({"bucket": "platform"}, r"Model 'm': metadata\.path is required"),
        ({"path": "m"}, r"metadata\.bucket is required"),
        ({"bucket": "dev", "path": "m"}, r"'dev' is not allowed for Model.*platform"),
        ({"bucket": "platform", "path": 3}, "non-empty string"),
        ({"bucket": "platform", "path": "   "}, "non-empty string"),
        ({"bucket": "platform", "path": "/x"}, "start or end"),
        ({"bucket": "platform", "path": "x/"}, "start or end"),
        ({"bucket": "platform", "path": "a//b"}, "empty segment"),
        ({"bucket": "platform", "path": "a/../b"}, r"'\.' or '\.\.'"),
        ({"bucket": "platform", "path": "a/./b"}, r"'\.' or '\.\.'"),
        ({"bucket": "platform", "path": "a\x00b"}, "control characters"),
        ({"bucket": "platform", "path": "openai/gpt-5"}, "single Core name"),
        ({"bucket": "platform", "path": "a b"}, "single Core name"),
        ({"bucket": "platform", "path": "a#b"}, "single Core name"),
    ],
)
def test_check_placement_rejects(metadata, match):
    with pytest.raises(kinds.KindError, match=match):
        kinds.check_placement(kinds.MODEL, metadata, "Model 'm'")


def test_core_only_kind_accepts_a_free_bucket_but_not_a_blank_one():
    kinds.check_placement(kinds.APPLICATION, {"bucket": "apps", "path": "a"}, "A")
    with pytest.raises(kinds.KindError, match="bucket must be a non-empty string"):
        kinds.check_placement(kinds.APPLICATION, {"bucket": " ", "path": "a"}, "A")


@pytest.mark.parametrize(
    ("spec", "messages"),
    [
        ({"endpoint": "http://a"}, 0),
        ({"mcp": {"endpoint": "http://m"}}, 0),
        ({"function": {"id": "f"}}, 0),
        ({"interfaces": {"openaiChatCompletions": {}}}, 0),
        ({"application_type_schema_id": "s"}, 0),
        ({"applicationTypeSchemaId": "s"}, 0),
        ({"endpoint": "@{env.E}"}, 0),
        ({"endpoint": "http://a", "applicationTypeSchemaId": "s"}, 1),
        ({"mcp": {}, "application_type_schema_id": "s"}, 1),
        ({"displayName": "A"}, 1),
        ({"endpoint": None}, 1),
        ("not a mapping", 0),
    ],
)
def test_application_runs_somewhere_or_uses_a_type_schema(spec, messages):
    found = kinds.APPLICATION.lint({"spec": spec}, "Application 'a'")
    assert len(found) == messages


def test_only_these_kinds_have_a_lint():
    assert [kind.name for kind in kinds.KINDS if kind.lint] == [
        "Application",
        "Router",
        "Package",
        "Policy",
        "PolicyAssignment",
    ]
