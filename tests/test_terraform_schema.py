"""Tests for the provider schema that drives the Terraform renderer's key mapping.

The schema is `terraform providers schema -json`; tests/fixtures/provider-schema.json
is a trimmed copy. Remote loading is served from localhost, so SECURE_SCHEMES is
widened to allow it; the production rule (HTTPS only) has its own test.
"""

import http.server
import json
import pathlib
import sys
import threading

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import catalog_source
import kinds
import terraform

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "provider-schema.json"
MODEL = "registry.terraform.io/epam/aidial"


def fixture_document():
    return json.loads(FIXTURE.read_text())


def make_schema(document=None, source="schema.json"):
    return terraform.ProviderSchema(document or fixture_document(), source)


def model_attributes(schema=None):
    return (schema or make_schema()).attributes_for("aidial_model")


# --- 2.1 the fixture --------------------------------------------------------


def test_fixture_is_a_provider_schema_export():
    document = fixture_document()
    assert MODEL in document["provider_schemas"]
    resources = document["provider_schemas"][MODEL]["resource_schemas"]
    assert {"aidial_model", "aidial_role"} <= set(resources)


# --- 2.2 loading ------------------------------------------------------------


def test_loads_a_local_file_relative_to_the_base_dir(tmp_path):
    (tmp_path / "tf-schema.json").write_text(FIXTURE.read_text())
    schema = terraform.load_schema("tf-schema.json", tmp_path)
    assert "display_name" in schema.attributes_for("aidial_model")


def test_loads_an_absolute_path(tmp_path):
    schema = terraform.load_schema(str(FIXTURE), tmp_path / "elsewhere")
    assert "name" in schema.attributes_for("aidial_role")


def test_missing_file_is_named(tmp_path):
    with pytest.raises(terraform.TerraformError, match="cannot read terraform.schema"):
        terraform.load_schema("nope.json", tmp_path)


def test_malformed_json_is_fatal(tmp_path):
    (tmp_path / "bad.json").write_text("{not json")
    with pytest.raises(terraform.TerraformError, match="not valid JSON"):
        terraform.load_schema("bad.json", tmp_path)


def test_json_that_is_not_a_schema_export_is_fatal(tmp_path):
    (tmp_path / "other.json").write_text('{"hello": 1}')
    with pytest.raises(terraform.TerraformError, match="not a provider schema export"):
        terraform.load_schema("other.json", tmp_path)


def test_unsupported_format_version_is_fatal(tmp_path):
    document = {**fixture_document(), "format_version": "2.0"}
    (tmp_path / "v2.json").write_text(json.dumps(document))
    with pytest.raises(terraform.TerraformError, match="format_version 2.0"):
        terraform.load_schema("v2.json", tmp_path)


def test_plain_http_is_refused_without_the_test_override():
    with pytest.raises(terraform.TerraformError, match="only HTTPS"):
        terraform.load_schema("http://example.com/schema.json", pathlib.Path("."))


@pytest.mark.parametrize("url", ["ftp://example.com/s.json", "file:///tmp/s.json"])
def test_other_url_schemes_are_refused(url):
    with pytest.raises(terraform.TerraformError, match="only HTTPS"):
        terraform.load_schema(url, pathlib.Path("."))


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        type(self).seen.append(dict(self.headers))
        route = self.routes.get(self.path)
        if route is None:
            self.send_error(404, "Not Found")
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(route)

    def log_message(self, *args):
        pass


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(catalog_source, "SECURE_SCHEMES", ("https", "http"))
    handler = type("Handler", (_Handler,), {"routes": {}, "seen": []})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    handler.base = f"http://127.0.0.1:{server.server_port}"
    try:
        yield handler
    finally:
        server.shutdown()
        server.server_close()


def test_loads_a_schema_over_the_network(web, tmp_path):
    web.routes["/tf-schema.json"] = FIXTURE.read_bytes()
    schema = terraform.load_schema(web.base + "/tf-schema.json", tmp_path)
    assert "pricing" in schema.attributes_for("aidial_model")


def test_download_sends_no_credentials(web, tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOG_TOKEN", "do-not-send")
    web.routes["/s.json"] = FIXTURE.read_bytes()
    terraform.load_schema(web.base + "/s.json", tmp_path)
    assert all("Authorization" not in headers for headers in web.seen)


def test_http_error_names_status_and_url(web, tmp_path):
    with pytest.raises(terraform.TerraformError, match="HTTP 404"):
        terraform.load_schema(web.base + "/missing.json", tmp_path)


def test_credentials_in_a_url_are_masked_in_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(catalog_source, "SECURE_SCHEMES", ("https", "http"))
    with pytest.raises(terraform.TerraformError) as error:
        terraform.load_schema("http://user:hunter2@127.0.0.1:9/s.json", tmp_path)
    assert "hunter2" not in str(error.value)


# --- 2.3 resource lookup ----------------------------------------------------


def test_lookup_uses_resource_schemas_not_data_sources():
    attributes = make_schema().attributes_for("aidial_role")
    assert "cost_limit" in attributes
    assert "cost_limit_day" not in attributes


def test_missing_resource_is_named():
    with pytest.raises(
        terraform.TerraformError, match="no resource 'aidial_nonexistent'"
    ):
        make_schema().attributes_for("aidial_nonexistent")


def test_resource_in_several_providers_is_ambiguous():
    document = fixture_document()
    document["provider_schemas"]["registry.terraform.io/other/dial"] = document[
        "provider_schemas"
    ][MODEL]
    with pytest.raises(terraform.TerraformError, match="several providers") as error:
        make_schema(document).attributes_for("aidial_model")
    assert MODEL in str(error.value) and "other/dial" in str(error.value)


# --- 3.1 attribute types ----------------------------------------------------


def convert(spec, attributes, unknown=None):
    return terraform.to_snake_keys(spec, attributes, unknown)


def attrs_of(**attributes):
    return attributes


@pytest.mark.parametrize(
    "attribute",
    [
        {"type": "string"},
        {"type": ["set", "string"]},
        {"type": ["map", "string"]},
        {"type": ["map", ["map", "string"]]},
        {"type": "dynamic"},
        {"type": ["list", ["set", "string"]]},
    ],
)
def test_data_typed_attributes_pass_through_unchanged(attribute):
    value = {"someKey": {"Nested-Key": ["a", {"camelCase": 1}]}}
    out = convert({"extraThing": value}, {"extra_thing": attribute})
    assert out == {"extra_thing": value}


def test_object_type_recurses_by_attribute_name():
    attributes = {
        "box": {"type": ["object", {"max_size": "number", "tags": ["map", "string"]}]}
    }
    out = convert({"box": {"maxSize": 1, "tags": {"someTag": "x"}}}, attributes)
    assert out == {"box": {"max_size": 1, "tags": {"someTag": "x"}}}


@pytest.mark.parametrize("mode", ["single", "list", "set", "group"])
def test_nested_type_recurses(mode):
    attributes = {
        "limits": {
            "nested_type": {
                "attributes": {"max_prompt_tokens": {"type": "number"}},
                "nesting_mode": mode,
            }
        }
    }
    value = (
        [{"maxPromptTokens": 1}] if mode in ("list", "set") else {"maxPromptTokens": 1}
    )
    out = convert({"limits": value}, attributes)
    expected = (
        [{"max_prompt_tokens": 1}]
        if mode in ("list", "set")
        else {"max_prompt_tokens": 1}
    )
    assert out == {"limits": expected}


def test_map_nesting_keeps_keys_and_converts_values():
    attributes = {
        "interfaces": {
            "nested_type": {
                "attributes": {"base_url": {"type": "string"}},
                "nesting_mode": "map",
            }
        }
    }
    out = convert({"interfaces": {"anthropicMessages": {"baseUrl": "u"}}}, attributes)
    assert out == {"interfaces": {"anthropicMessages": {"base_url": "u"}}}


def test_map_of_objects_type_is_keyed():
    attributes = {"by_name": {"type": ["map", ["object", {"max_size": "number"}]]}}
    out = convert({"byName": {"someName": {"maxSize": 2}}}, attributes)
    assert out == {"by_name": {"someName": {"max_size": 2}}}


def test_values_that_do_not_match_the_type_are_left_alone():
    attributes = {
        "limits": {"nested_type": {"attributes": {}, "nesting_mode": "single"}}
    }
    assert convert({"limits": "unlimited"}, attributes) == {"limits": "unlimited"}


# --- 3.2 key matching and fallback -------------------------------------------


def test_exact_attribute_name_wins_over_conversion():
    out = convert(
        {"features": {"auto_caching_supported": True, "rateEndpoint": "r"}},
        model_attributes(),
    )
    assert out == {"features": {"auto_caching_supported": True, "rate_endpoint": "r"}}


def test_cache_pricing_follows_the_schema():
    out = convert(
        {"pricing": {"cacheRead": "1e-7", "cacheWrite": "2e-7"}}, model_attributes()
    )
    assert out == {"pricing": {"cache_read": "1e-7", "cache_write": "2e-7"}}


def test_interfaces_keys_are_kept_by_the_schema():
    out = convert(
        {"interfaces": {"anthropicMessages": {"baseUrl": "u"}}}, model_attributes()
    )
    assert out == {"interfaces": {"anthropicMessages": {"base_url": "u"}}}


def test_free_form_containers_follow_their_schema_type():
    spec = {
        "defaults": {"customFields": {"reasoningEffort": "high"}},
        "defaultHeaders": {"X-Custom": "v"},
        "upstreams": [
            {
                "extraData": {"awsRegion": "r"},
                "secretExtraData": {"apiToken": "t"},
                "responsesEndpoint": "e",
            }
        ],
    }
    out = convert(spec, model_attributes())
    assert out == {
        "defaults": {"customFields": {"reasoningEffort": "high"}},
        "default_headers": {"X-Custom": "v"},
        "upstreams": [
            {
                "extra_data": {"awsRegion": "r"},
                "secret_extra_data": {"apiToken": "t"},
                "responses_endpoint": "e",
            }
        ],
    }


def test_role_limits_are_opaque_and_keep_model_ids():
    attributes = make_schema().attributes_for("aidial_role")
    out = convert(
        {"limits": {"Claude.Opus": {"maxTotal": 1}}, "costLimit": {"day": 5}},
        attributes,
    )
    assert out == {"limits": {"Claude.Opus": {"maxTotal": 1}}, "cost_limit": {"day": 5}}


def test_application_features_follow_the_schema_and_are_dropped_without_one():
    """`features` is a typed object in the provider: with a schema its keys become
    snake_case; without one they stay camelCase, which Terraform silently drops."""
    spec = {"features": {"systemPromptSupported": True, "rateEndpoint": "http://x/r"}}
    meta = {"bucket": "platform", "path": "app"}
    with_schema = terraform.build_attributes(
        spec, "app", meta, make_schema(), kinds.APPLICATION
    )
    assert with_schema["features"] == {
        "system_prompt_supported": True,
        "rate_endpoint": "http://x/r",
    }
    without = terraform.build_attributes(spec, "app", meta, None, kinds.APPLICATION)
    assert without["features"] == spec["features"]


def test_unknown_key_is_snake_cased_and_recorded():
    unknown = set()
    out = convert({"newFlagEnabled": True}, model_attributes(), unknown)
    assert out == {"new_flag_enabled": True}
    assert unknown == {"newFlagEnabled"}


def test_unknown_container_follows_the_name_sets():
    unknown = set()
    out = convert(
        {"extraData": {"awsRegion": "r"}, "other": {"someKey": 1}},
        model_attributes(),
        unknown,
    )
    assert out == {"extra_data": {"awsRegion": "r"}, "other": {"some_key": 1}}


def test_unknown_nested_path_is_recorded_with_its_parents():
    unknown = set()
    convert(
        {"upstreams": [{"tier": 1, "newField": 2}]},
        model_attributes(),
        unknown,
    )
    assert unknown == {"upstreams.newField"}


def test_without_a_schema_the_name_sets_decide_everything():
    out = terraform.to_snake_keys(
        {
            "newFlagEnabled": 1,
            "extraData": {"camelKey": 1},
            "pricing": {"cacheRead": "x"},
        }
    )
    assert out == {
        "new_flag_enabled": 1,
        "extra_data": {"camelKey": 1},
        "pricing": {"cache_read": "x"},
    }


# --- 3.3 warning, and rendering ----------------------------------------------


def render(spec, schema, model_id="openai.gpt-5.chat", as_json=False):
    return terraform.render(
        spec,
        model_id,
        {"bucket": "platform", "path": model_id},
        as_json=as_json,
        schema=schema,
    )


def test_render_uses_the_schema():
    schema = make_schema()
    text = render({"pricing": {"cacheRead": "1e-7"}, "displayName": "x"}, schema)
    assert "cache_read" in text and "cacheRead" not in text
    assert schema.warning() is None


def test_warning_is_one_line_naming_every_unknown_path_once():
    schema = make_schema(source="tf-schema.json")
    render({"newField": 1}, schema, model_id="a.one")
    render({"newField": 2, "limits": {"extraLimit": 3}}, schema, model_id="b.two")
    warning = schema.warning()
    assert warning.count("\n") == 0
    assert warning.count("aidial_model.newField") == 1
    assert "aidial_model.limits.extraLimit" in warning
    assert "tf-schema.json" in warning


def test_render_needs_the_kinds_resource_in_the_schema():
    document = fixture_document()
    resources = document["provider_schemas"][MODEL]["resource_schemas"]
    del resources["aidial_model"]
    with pytest.raises(terraform.TerraformError, match="no resource 'aidial_model'"):
        render({"displayName": "x"}, make_schema(document))


def test_role_render_uses_the_role_resource_and_keeps_limit_ids():
    schema = make_schema()
    text = terraform.render(
        {"limits": {"Claude.Opus": {"maxTotal": 1}}, "displayName": "r"},
        "user",
        {"bucket": "platform", "path": "user"},
        kind=kinds.ROLE,
        schema=schema,
    )
    assert "Claude.Opus" in text
    assert schema.warning() is None


def test_meta_matches_fixture():
    meta = json.loads(FIXTURE.with_name("provider-schema.meta.json").read_text())
    assert meta["provider"]["source"] == MODEL
    assert MODEL.endswith("/" + terraform.PROVIDER_SOURCE)
    assert meta["provider"]["version"] == terraform.PROVIDER_VERSION


def test_provider_030_types_the_price_branches_as_dynamic():
    pricing = model_attributes()["pricing"]["nested_type"]["attributes"]
    assert pricing["completion"]["nested_type"]["attributes"]["if_true"]["type"] == (
        "dynamic"
    )


def test_conditional_price_converts_under_the_schema():
    spec = {
        "type": "chat",
        "pricing": {
            "completion": {
                "test": {"field": "promptTokens", "operator": ">", "value": 1},
                "ifTrue": "0.2",
                "ifFalse": {
                    "test": {"field": "a", "operator": "<", "value": 2},
                    "ifTrue": "0.1",
                    "ifFalse": "0.3",
                },
            }
        },
    }
    schema = make_schema()
    with_schema = terraform.build_attributes(
        spec, "m", {"bucket": "platform", "path": "m"}, schema
    )
    without = terraform.build_attributes(spec, "m", {"bucket": "platform", "path": "m"})
    assert with_schema == without
    assert with_schema["pricing"]["completion"]["if_false"]["if_true"] == "0.1"
    assert schema.warning() is None


def test_auth_header_name_is_described_by_the_schema():
    schema = make_schema()
    spec = {
        "type": "chat",
        "upstreams": [{"authType": {"type": "CUSTOM_HEADER", "headerName": "X-K"}}],
    }
    body = terraform.build_attributes(
        spec, "m", {"bucket": "platform", "path": "m"}, schema
    )
    assert body["upstreams"][0] == {
        "auth_type": "CUSTOM_HEADER",
        "auth_header_name": "X-K",
    }
    assert schema.warning() is None
