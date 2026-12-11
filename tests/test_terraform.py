"""Unit tests for the Terraform renderers.

Concentrated on the places where the mapping is not a mechanical rename: the
containers whose keys must survive untouched, HCL string escaping, and the
`terraform fmt` alignment rule that keeps generated files canonical.
"""

import json
import pathlib
import re
import shutil
import subprocess

import pytest

from ai_dial_catalog_resolver import kinds, terraform


def meta(path, bucket="platform"):
    """The placement a resolved document carries."""
    return {"bucket": bucket, "path": path}


def render(spec, model_id="openai.gpt-5.chat", as_json=False, metadata=None):
    return terraform.render(spec, model_id, metadata or meta(model_id), as_json=as_json)


def render_role(spec, role_id="user", metadata=None):
    return terraform.render(spec, role_id, metadata or meta(role_id), kind=kinds.ROLE)


def test_role_share_values_are_json_encoded_like_limits():
    spec = {"limits": {"a.chat": {"minute": 1}}, "share": {"someapp": {"minute": 10}}}
    hcl = render_role(spec)
    assert re.search(r"share\s*=\s*\{\s*someapp\s*=\s*jsonencode\(", hcl)
    document = json.loads(
        terraform.render(spec, "user", meta("user"), as_json=True, kind=kinds.ROLE)
    )
    share = document["resource"]["aidial_role"]["user"]["share"]
    assert json.loads(share["someapp"]) == {"minute": 10}


def attr(text, key):
    """A single-line attribute's rendered value, ignoring fmt alignment padding."""
    found = re.search(rf"^\s*{re.escape(key)}\s*=\s*(.+)$", text, re.MULTILINE)
    return found.group(1) if found else None


# --- key mapping -----------------------------------------------------------


@pytest.mark.parametrize(
    "camel,snake",
    [
        ("displayName", "display_name"),
        ("iconUrl", "icon_url"),
        ("maxPromptTokens", "max_prompt_tokens"),
        ("overrideName", "override_name"),
        ("userRoles", "user_roles"),
        ("forwardAuthToken", "forward_auth_token"),
        ("unit", "unit"),
        ("base_url", "base_url"),
    ],
)
def test_camel_to_snake(camel, snake):
    assert terraform.camel_to_snake(camel) == snake


def test_nested_field_names_convert():
    out = terraform.to_snake_keys(
        {"limits": {"maxPromptTokens": 1}, "upstreams": [{"responsesEndpoint": "u"}]}
    )
    assert out == {
        "limits": {"max_prompt_tokens": 1},
        "upstreams": [{"responses_endpoint": "u"}],
    }


@pytest.mark.parametrize(
    "container,inner",
    [
        ("features", {"auto_caching_supported": True}),
        ("defaultHeaders", {"X-Custom-Header": "v"}),
        (
            "defaults",
            {"custom_fields": {"configuration": {"reasoning": {"effort": "high"}}}},
        ),
    ],
)
def test_opaque_containers_keep_their_data_keys(container, inner):
    """These hold flags and header names -- not field names -- at every depth."""
    out = terraform.to_snake_keys({container: inner})
    assert out[terraform.camel_to_snake(container)] == inner


def test_interfaces_keeps_provider_keys_but_converts_their_fields():
    """`interfaces` is one level opaque, not fully opaque.

    The provider identifier (`anthropicMessages`) is data -- a blanket
    recursive rename would turn it into `anthropic_messages` and break it.
    But the provider's own config is ordinary field names, so `baseUrl`
    becomes `base_url` just like `limits.maxPromptTokens` does.
    """
    out = terraform.to_snake_keys(
        {"interfaces": {"anthropicMessages": {"baseUrl": "http://x"}}}
    )
    assert out == {"interfaces": {"anthropicMessages": {"base_url": "http://x"}}}


def test_extra_data_key_converts_but_contents_are_left_alone():
    """The provider spells this attribute `extra_data`: the key converts normally,
    but its contents are data, not field names."""
    out = terraform.to_snake_keys(
        {
            "upstreams": [
                {"extraData": {"aws_assume_role_arn": "arn:x", "region": "us-east-1"}}
            ]
        }
    )
    assert out["upstreams"][0] == {
        "extra_data": {"aws_assume_role_arn": "arn:x", "region": "us-east-1"}
    }


def test_cache_pricing_keys_convert_to_snake_case():
    """The provider spells these `cache_read`/`cache_write`, like every other field."""
    out = terraform.to_snake_keys(
        {"pricing": {"unit": "token", "cacheRead": "1e-7", "cacheWrite": "2e-7"}}
    )
    assert out["pricing"] == {
        "unit": "token",
        "cache_read": "1e-7",
        "cache_write": "2e-7",
    }


def test_secret_extra_data_key_converts_but_contents_are_left_alone():
    out = terraform.to_snake_keys(
        {"upstreams": [{"secretExtraData": {"apiToken": "t", "Role-ARN": "r"}}]}
    )
    assert out["upstreams"][0] == {
        "secret_extra_data": {"apiToken": "t", "Role-ARN": "r"}
    }


def test_cost_limit_key_converts_to_snake_case():
    """costLimit follows the ordinary field-name rename like any other key."""
    out = terraform.to_snake_keys({"costLimit": {"day": 50, "month": 500}})
    assert out == {"cost_limit": {"day": 50, "month": 500}}


# --- resource label --------------------------------------------------------


@pytest.mark.parametrize(
    "model_id,label",
    [
        ("openai.gpt-5.6-luna-2026-07-09", "openai_gpt_5_6_luna_2026_07_09"),
        ("dial.claude-opus-4-6@default", "dial_claude_opus_4_6_default"),
        ("bedrock.anthropic.claude-v1:0", "bedrock_anthropic_claude_v1_0"),
    ],
)
def test_resource_label_sanitises(model_id, label):
    assert terraform.resource_label(model_id) == label


def test_label_never_starts_with_a_digit():
    assert terraform.resource_label("4o.chat").startswith("_")


def test_labels_do_not_collide_for_dial_twins():
    """The reason the label comes from the model id and not overrideName."""
    assert terraform.resource_label("openai.gpt-5.6-luna") != terraform.resource_label(
        "dial.gpt-5.6-luna"
    )


# --- type enum -------------------------------------------------------------


@pytest.mark.parametrize(
    "given,expected",
    [
        ("chat", "CHAT"),
        ("embedding", "EMBEDDING"),
        ("moderation", "MODERATION"),
        ("Transcription", "TRANSCRIPTION"),
    ],
)
def test_type_is_uppercased_to_the_enum(given, expected):
    assert attr(render({"type": given}), "type") == f'"{expected}"'


def test_unknown_type_is_fatal():
    with pytest.raises(terraform.TerraformError, match="unknown spec.type"):
        render({"type": "telepathy"})


# --- meta fields -----------------------------------------------------------


def test_bucket_and_path_are_the_documents_metadata():
    out = render({"type": "chat"}, "openai.gpt-5.chat", metadata=meta("models/gpt-5"))
    assert attr(out, "bucket") == '"platform"'
    assert attr(out, "path") == '"models/gpt-5"'


def test_name_is_never_written():
    """The provider computes `name`, so neither a default nor the spec's is written."""
    out = render({"type": "chat", "name": "from-spec"})
    assert attr(out, "name") is None
    assert "from-spec" not in out
    assert attr(render_role({"limits": {}}), "name") is None


def test_a_role_is_known_by_its_path_for_links():
    values = kinds.ROLE.link_values({}, "user", meta("team.user"))
    assert values == ["user", "roles/platform/team.user"]


# --- HCL escaping ----------------------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [
        ('say "hi"', r"\"hi\""),
        ("back\\slash", r"back\\slash"),
        ("line\nbreak", r"line\nbreak"),
    ],
)
def test_hcl_strings_are_escaped(value, expected):
    assert expected in render({"description": value, "type": "chat"})


@pytest.mark.parametrize(
    "value",
    [
        "${var.ai_proxy_key}",
        "Bearer ${var.token}",
        "%{if var.on}x%{endif}",
        "$${literal}",
        "%%{literal}",
    ],
)
def test_interpolation_sequences_pass_through_in_values(value):
    """Terraform evaluates these; `$${` and `%%{` are its own literal spelling."""
    assert f'"{value}"' in render({"description": value, "type": "chat"})


@pytest.mark.parametrize("value", ["${var.k}", "Bearer ${var.t}", "$${literal}"])
def test_tf_and_tf_json_treat_interpolation_alike(value):
    spec = {"description": value, "type": "chat"}
    assert f'"{value}"' in render(spec)
    assert (
        json.loads(render(spec, as_json=True))["resource"]["aidial_model"][
            "openai_gpt_5_chat"
        ]["description"]
        == value
    )


def test_interpolation_in_attribute_keys_stays_escaped():
    out = render({"type": "chat", "defaults": {"a ${b}": "x"}})
    assert '"a $${b}"' in out


# --- fmt-canonical output --------------------------------------------------


def test_alignment_runs_reset_after_a_multiline_value():
    """`terraform fmt` aligns runs of single-line attributes only."""
    out = render(
        {"type": "chat", "a": "x", "longer_key": "y", "items": ["one", "two"], "b": "z"}
    )
    lines = out.splitlines()
    # Before the list: aligned to the widest key in that run ("longer_key").
    assert '  longer_key = "y"' in lines
    assert '  a          = "x"' in lines
    # The multi-line attribute itself gets no padding...
    assert "  items = [" in lines
    # ...and the run after it starts over.
    assert '  b = "z"' in lines


def test_empty_collections_stay_inline():
    out = render({"type": "chat", "interfaces": {}, "interceptors": []})
    assert attr(out, "interfaces") == "{}"
    assert attr(out, "interceptors") == "[]"


# --- JSON form -------------------------------------------------------------


def test_json_uses_terraform_json_syntax():
    document = json.loads(render({"type": "chat", "displayName": "X"}, as_json=True))
    assert list(document) == ["resource"]
    resource = document["resource"]["aidial_model"]["openai_gpt_5_chat"]
    assert resource["type"] == "CHAT"
    assert resource["display_name"] == "X"
    assert resource["bucket"] == "platform"


def test_both_formats_carry_identical_attributes():
    spec = {
        "type": "chat",
        "displayName": "X",
        "limits": {"maxPromptTokens": 5},
        "upstreams": [{"endpoint": "u", "extraData": {"region": "r"}}],
        "interfaces": {"anthropicMessages": {"base_url": "b"}},
    }
    from_json = json.loads(render(spec, as_json=True))["resource"]["aidial_model"][
        "openai_gpt_5_chat"
    ]
    assert from_json == terraform.build_attributes(
        spec, "openai.gpt-5.chat", meta("openai.gpt-5.chat")
    )


def test_pricing_strings_are_not_turned_into_floats():
    """The hand-made example had "2.0000000000000002e-7"; strings stay strings."""
    out = render({"type": "chat", "pricing": {"prompt": "0.0000002"}})
    assert 'rate = "0.0000002"' in out


def test_resource_types_use_the_aidial_prefix():
    spec = {"name": "x", "type": "chat"}
    assert terraform.MODEL_RESOURCE == "aidial_model"
    assert terraform.ROLE_RESOURCE == "aidial_role"
    model = json.loads(terraform.render(spec, "m", meta("m"), as_json=True))
    assert list(model["resource"]) == ["aidial_model"]
    role = json.loads(
        terraform.render(
            {"name": "r"},
            "r",
            meta("r"),
            as_json=True,
            kind=kinds.ROLE,
        )
    )
    assert list(role["resource"]) == ["aidial_role"]


# --- catalog schemas -------------------------------------------------------

CATALOG_SCHEMA = {
    "$id": "https://x/basic",
    "type": "object",
    "properties": {"maxTokens": {"type": "integer"}},
}


def render_catalog_schema(spec=None, as_json=False, schema=None):
    return terraform.render(
        spec or CATALOG_SCHEMA,
        "basic",
        meta("basic"),
        as_json=as_json,
        kind=kinds.CATALOG_SCHEMA,
        schema=schema,
    )


def test_catalog_schema_hcl_encodes_the_whole_spec_and_has_no_name():
    out = render_catalog_schema()
    assert out.startswith('resource "aidial_catalog_schema" "basic" {\n')
    assert attr(out, "bucket") == '"platform"'
    assert attr(out, "path") == '"basic"'
    assert not re.search(r"^\s*name\s*=", out, re.MULTILINE)
    assert "schema = jsonencode({" in out
    assert '"$id"' in out and "maxTokens = {" in out and "max_tokens" not in out


def test_catalog_schema_json_is_a_string_equal_to_the_spec():
    document = json.loads(render_catalog_schema(as_json=True))
    resource = document["resource"]["aidial_catalog_schema"]["basic"]
    assert set(resource) == {"bucket", "path", "schema"}
    assert isinstance(resource["schema"], str)
    assert json.loads(resource["schema"]) == CATALOG_SCHEMA


def test_catalog_schema_keys_survive_with_a_provider_schema():
    schema = terraform.load_schema(
        str(pathlib.Path(__file__).parent / "fixtures" / "provider-schema.json"), "."
    )
    document = json.loads(render_catalog_schema(as_json=True, schema=schema))
    resource = document["resource"]["aidial_catalog_schema"]["basic"]
    assert json.loads(resource["schema"]) == CATALOG_SCHEMA
    assert schema.warning() is None


def test_catalog_schema_hcl_is_terraform_fmt_canonical(tmp_path):
    terraform_cli = shutil.which("terraform")
    if terraform_cli is None:
        pytest.skip("terraform is not installed")
    target = tmp_path / "basic.tf"
    target.write_text(render_catalog_schema())
    checked = subprocess.run(
        [terraform_cli, "fmt", "-check", "-diff", str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert checked.returncode == 0, checked.stdout


# --- keys and routes -------------------------------------------------------

PROVIDER_SCHEMA = str(
    pathlib.Path(__file__).parent / "fixtures" / "provider-schema.json"
)

KEY = {"key": "${var.ci_key}", "project": "ci", "roles": ["user"], "secured": True}
ROUTE = {
    "paths": ["/health"],
    "methods": ["GET"],
    "response": {"status": 200, "body": "ok"},
    "rewritePath": False,
    "userRoles": ["user"],
    "upstreams": [{"endpoint": "https://u.example.com", "extraData": {"someKey": "v"}}],
}


def render_kind(kind, spec, name, as_json=False, schema=None):
    return terraform.render(
        spec,
        name,
        meta(name),
        as_json=as_json,
        kind=kind,
        schema=schema,
    )


@pytest.mark.parametrize("with_schema", [False, True])
def test_key_hcl_has_no_name(with_schema):
    schema = terraform.load_schema(PROVIDER_SCHEMA, ".") if with_schema else None
    out = render_kind(kinds.KEY, KEY, "ci", schema=schema)
    assert out.startswith('resource "aidial_key" "ci" {\n')
    assert attr(out, "bucket") == '"platform"'
    assert attr(out, "path") == '"ci"'
    assert attr(out, "key") == '"${var.ci_key}"'
    assert attr(out, "project") == '"ci"'
    assert re.search(r'roles\s*=\s*\[\s*"user",\s*\]', out)
    assert attr(out, "secured") == "true"
    assert not re.search(r"^\s*name\s*=", out, re.MULTILINE)
    if schema:
        assert schema.warning() is None


@pytest.mark.parametrize("with_schema", [False, True])
def test_key_json(with_schema):
    schema = terraform.load_schema(PROVIDER_SCHEMA, ".") if with_schema else None
    document = json.loads(render_kind(kinds.KEY, KEY, "ci", True, schema))
    resource = document["resource"]["aidial_key"]["ci"]
    assert resource == {
        "bucket": "platform",
        "path": "ci",
        "key": "${var.ci_key}",
        "project": "ci",
        "roles": ["user"],
        "secured": True,
    }


@pytest.mark.parametrize("with_schema", [False, True])
def test_route_hcl_and_json(with_schema):
    schema = terraform.load_schema(PROVIDER_SCHEMA, ".") if with_schema else None
    out = render_kind(kinds.ROUTE, ROUTE, "health", schema=schema)
    assert out.startswith('resource "aidial_route" "health" {\n')
    assert attr(out, "name") is None
    assert re.search(r'paths\s*=\s*\[\s*"/health",\s*\]', out)
    assert re.search(r'methods\s*=\s*\[\s*"GET",\s*\]', out)
    assert attr(out, "rewrite_path") == "false"
    assert re.search(r'user_roles\s*=\s*\[\s*"user",\s*\]', out)
    assert "response = {" in out and "extra_data = {" in out
    assert "someKey" in out and "some_key" not in out
    if schema:
        assert schema.warning() is None
    resource = json.loads(render_kind(kinds.ROUTE, ROUTE, "health", True, schema))[
        "resource"
    ]["aidial_route"]["health"]
    assert "name" not in resource and resource["rewrite_path"] is False
    assert resource["upstreams"][0]["extra_data"] == {"someKey": "v"}


@pytest.mark.parametrize("kind,spec", [(kinds.KEY, KEY), (kinds.ROUTE, ROUTE)])
def test_key_and_route_hcl_are_terraform_fmt_canonical(tmp_path, kind, spec):
    terraform_cli = shutil.which("terraform")
    if terraform_cli is None:
        pytest.skip("terraform is not installed")
    target = tmp_path / "x.tf"
    if kind is kinds.KEY:
        # a string that is only "${var.x}" is rewritten by fmt to var.x; the
        # renderer keeps interpolations as written
        spec = {**spec, "key": "Bearer ${var.ci_key}"}
    target.write_text(render_kind(kind, spec, "x"))
    checked = subprocess.run(
        [terraform_cli, "fmt", "-check", "-diff", str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert checked.returncode == 0, checked.stdout


# --- links to other resources ------------------------------------------------


def test_a_link_is_written_bare_in_hcl():
    ref = terraform.TerraformRef("aidial_catalog_schema.basic.schema_id")
    text = terraform._attributes({"catalog_schema_id": ref}, 1)
    assert attr(text, "catalog_schema_id") == "aidial_catalog_schema.basic.schema_id"
    assert '"' not in text


def test_a_list_mixes_links_and_strings_in_hcl():
    value = [terraform.TerraformRef("aidial_role.user.name"), "external"]
    text = terraform._attributes({"user_roles": value}, 1)
    assert "aidial_role.user.name,\n" in text
    assert '"external",' in text
    assert text.index("aidial_role.user.name") < text.index('"external"')


def test_a_link_is_an_interpolation_string_in_terraform_json():
    unwrapped = terraform._unwrap_json_encode(
        {
            "catalog_schema_id": terraform.TerraformRef(
                "aidial_catalog_schema.basic.schema_id"
            ),
            "user_roles": [terraform.TerraformRef("aidial_role.user.name"), "external"],
        }
    )
    assert unwrapped == {
        "catalog_schema_id": "${aidial_catalog_schema.basic.schema_id}",
        "user_roles": ["${aidial_role.user.name}", "external"],
    }


# --- upstream authentication and conditional prices --------------------------

AUTH_SPEC = {
    "type": "chat",
    "upstreams": [
        {
            "endpoint": "http://u",
            "authType": {"type": "CUSTOM_HEADER", "headerName": "X-Api-Key"},
        }
    ],
}
NESTED_PRICE = {
    "unit": "token",
    "completion": {
        "test": {"field": "promptTokens", "operator": ">", "value": 1000},
        "ifTrue": "0.2",
        "ifFalse": {
            "test": {"field": "promptTokens", "operator": "<", "value": 10},
            "ifTrue": "0.1",
            "ifFalse": "0.3",
        },
    },
}


def _attrs(spec, kind=None, schema=None):
    kwargs = {"kind": kind} if kind else {}
    return terraform.build_attributes(
        spec, "m", {"bucket": "platform", "path": "m"}, schema, **kwargs
    )


def test_model_provider_is_written_as_provider_name():
    attrs = _attrs({"type": "chat", "provider": "openai", "endOfService": "2027-01-01"})
    assert attrs["provider_name"] == "openai"
    assert "provider" not in attrs
    assert attrs["end_of_service"] == "2027-01-01"


def test_auth_type_object_is_flattened():
    upstream = _attrs(AUTH_SPEC)["upstreams"][0]
    assert upstream["auth_type"] == "CUSTOM_HEADER"
    assert upstream["auth_header_name"] == "X-Api-Key"


def test_auth_type_string_is_written_unchanged():
    spec = {"type": "chat", "upstreams": [{"authType": "BEARER"}]}
    assert _attrs(spec)["upstreams"][0] == {"auth_type": "BEARER"}


def test_auth_type_object_without_header_name():
    spec = {"type": "chat", "upstreams": [{"authType": {"type": "BEARER"}}]}
    assert _attrs(spec)["upstreams"][0] == {"auth_type": "BEARER"}


def test_auth_type_is_flattened_for_a_route_too():
    spec = {"upstreams": [{"authType": {"type": "API_KEY"}}]}
    assert _attrs(spec, kinds.ROUTE)["upstreams"][0] == {"auth_type": "API_KEY"}


def test_auth_type_in_terraform_json():
    text = terraform.render(AUTH_SPEC, "m", {"bucket": "platform", "path": "m"}, True)
    upstream = json.loads(text)["resource"]["aidial_model"]["m"]["upstreams"][0]
    assert upstream["auth_type"] == "CUSTOM_HEADER"
    assert upstream["auth_header_name"] == "X-Api-Key"


def test_the_spec_is_not_modified_by_flattening():
    _attrs(AUTH_SPEC)
    assert isinstance(AUTH_SPEC["upstreams"][0]["authType"], dict)


def test_nested_conditional_price_names():
    pricing = _attrs({"type": "chat", "pricing": NESTED_PRICE})["pricing"]
    inner = pricing["completion"]["if_false"]
    assert pricing["completion"]["if_true"] == "0.2"
    assert (inner["if_true"], inner["if_false"]) == ("0.1", "0.3")


def test_flat_prices_become_rate_objects():
    pricing = _attrs(
        {
            "type": "chat",
            "pricing": {
                "unit": "token",
                "prompt": "0.1",
                "completion": "0.2",
                "cacheRead": "1e-7",
                "cacheWrite": "2e-7",
            },
        }
    )["pricing"]
    assert pricing == {
        "unit": "token",
        "prompt": {"rate": "0.1"},
        "completion": {"rate": "0.2"},
        "cache_read": {"rate": "1e-7"},
        "cache_write": {"rate": "2e-7"},
    }


def test_conditional_price_is_not_wrapped_and_null_stays_null():
    pricing = _attrs(
        {
            "type": "chat",
            "pricing": {"prompt": None, "completion": NESTED_PRICE["completion"]},
        }
    )["pricing"]
    assert pricing["prompt"] is None
    assert "rate" not in pricing["completion"]
    assert pricing["completion"]["if_true"] == "0.2"


def test_flat_price_in_hcl():
    text = terraform.render(
        {"type": "chat", "pricing": {"prompt": "0.1"}},
        "m",
        {"bucket": "platform", "path": "m"},
    )
    assert 'rate = "0.1"' in text


def test_alias_target_is_flattened_to_target_path():
    body = terraform.build_attributes(
        {"presentAs": "model", "target": {"path": "models/gpt"}},
        "fast",
        {"bucket": "platform", "path": "fast"},
        kind=kinds.ALIAS,
    )
    assert body["present_as"] == "model"
    assert body["target_path"] == "models/gpt"
    assert "target" not in body


def test_alias_can_target_a_router():
    body = terraform.build_attributes(
        {"presentAs": "router", "target": {"path": "routers/fast"}},
        "fast",
        {"bucket": "platform", "path": "fast"},
        kind=kinds.ALIAS,
    )
    assert body["present_as"] == "router"
    assert body["target_path"] == "routers/fast"


def test_alias_target_with_other_keys_fails_loudly():
    with pytest.raises(terraform.TerraformError, match="spec.target.version"):
        terraform.build_attributes(
            {"target": {"path": "models/gpt", "version": "1"}},
            "fast",
            {"bucket": "platform", "path": "fast"},
            kind=kinds.ALIAS,
        )
