"""End-to-end tests over the bundled fixture repo.

These are what make ai-dial-catalog-resolver testable on its own: no consumer repo, no
catalog checkout, no `yq`. The fixture is deliberately small but exercises one
of each pipeline feature -- selection by predicate and by name, exclusion,
ordered groups, null-deletion, reference expansion, env
overrides and role validation.

Consumer repos verify their own output separately, by re-resolving in CI and
checking that `resolved/` comes back unchanged.
"""

import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests/fixtures"


def resolve(tmp_path, *args, env=None, mutate=None):
    """Copy the fixture repo, optionally break it, and run the resolver."""
    shutil.copytree(FIXTURES, tmp_path / "fix")
    consumer = tmp_path / "fix/consumer"
    if mutate:
        mutate(consumer)

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "resolve.py"),
            *args,
        ],
        cwd=consumer,
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "FIXTURE_KEY": "fixture-secret",
            "FIXTURE_ENV": "dev",
            **(env or {}),
        },
    )
    return result, consumer / "resolved/dev"


@pytest.fixture(scope="module")
def resolved(tmp_path_factory):
    result, out = resolve(tmp_path_factory.mktemp("ok"))
    assert result.returncode == 0, result.stderr
    return out


def read(out, name):
    return json.loads((out / name).read_text())


# --- selection -------------------------------------------------------------


def test_selects_by_predicate_and_by_name(resolved):
    """include.select takes the direct adapters; include.names adds one dial."""
    assert {p.name for p in resolved.glob("model.*.json")} == {
        "model.alpha.chat.json",
        "model.beta.chat.json",
        "model.dial.alpha.chat.json",
    }


def test_exclude_drops_reasoning_twin(resolved):
    assert not (resolved / "model.gamma.chat-reasoning.json").exists()


# --- groups ----------------------------------------------------------------


def test_group_applies_to_matching_models_only(resolved):
    assert read(resolved, "model.alpha.chat.json")["upstreams"][0]["weight"] == 1
    assert read(resolved, "model.beta.chat.json")["upstreams"] == []


def test_group_null_deletes_the_key(resolved):
    """dial-endpoint sets responsesEndpoint: null, which removes it."""
    assert "responsesEndpoint" not in read(resolved, "model.dial.alpha.chat.json")


@pytest.mark.parametrize(
    "find,replace,expected",
    [
        (
            "name: acme-upstreams",
            "name: wrong-name",
            "does not match group name",
        ),
        ("kind: Group", "kind: NotAGroup", "kind must be Group"),
        (
            "apiVersion: catalog.dialx.ai/v1alpha1",
            "apiVersion: models.dialx.ai/v1alpha1",
            "apiVersion must be catalog.dialx.ai/v1alpha1",
        ),
        ("name: acme-upstreams\n", "", "group has no name"),
        ("spec:", "bogus: true\nspec:", "unknown fields: .bogus"),
    ],
)
def test_group_invariants_are_enforced(tmp_path, find, replace, expected):
    def mutate(consumer):
        path = consumer / "groups/acme-upstreams.yaml"
        path.write_text(path.read_text().replace(find, replace))

    result, _ = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 1, result.stdout
    assert expected in result.stderr


# --- templating and secrets ------------------------------------------------


def test_no_endpoint_is_seeded(resolved):
    """An empty catalog endpoint stays empty; a literal one is untouched."""
    assert read(resolved, "model.alpha.chat.json")["endpoint"] == ""
    assert (
        read(resolved, "model.beta.chat.json")["endpoint"]
        == "https://beta.example/v1/literal"
    )


def test_group_endpoint_expands_references(resolved):
    assert (
        read(resolved, "model.dial.alpha.chat.json")["endpoint"]
        == "http://dial.dial-dev.svc/deployments/alpha/chat"
    )


def _endpoint_with_run_env(consumer):
    group = consumer / "groups/dial-endpoint.yaml"
    group.write_text(
        group.read_text().replace(
            "http://dial.dial-@{env.FIXTURE_ENV}.svc/deployments/@{spec.overrideName}/chat",
            "https://@{run.env}.example/@{spec.overrideName}",
        )
    )


def test_run_env_in_a_document_is_rejected(tmp_path):
    result, _ = resolve(tmp_path, mutate=_endpoint_with_run_env)
    assert result.returncode == 1
    assert "@{run.env}" in result.stderr and "dial.alpha.chat" in result.stderr
    assert "@{env.NAME}" in result.stderr


def test_run_reference_is_rejected_even_when_a_document_has_a_run_field(tmp_path):
    def mutate(consumer):
        _endpoint_with_run_env(consumer)
        path = consumer / "resources/dial-alpha.yaml"
        path.write_text(
            "apiVersion: catalog.dialx.ai/v1alpha1\nkind: Model\n"
            "name: dial.alpha.chat\nspec:\n  run:\n    env: from-document\n"
        )

    result, _ = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 1
    assert "@{run.env}" in result.stderr


PATHS = "resourcesPath: resources/\noutput:\n  path: resolved/dev/\n"


def _set_paths(replacement):
    def mutate(consumer):
        config = consumer / "config.yaml"
        text = config.read_text()
        assert PATHS in text
        config.write_text(text.replace(PATHS, replacement))

    return mutate


def test_default_paths_are_resources_and_resolved(tmp_path):
    result, _ = resolve(tmp_path, mutate=_set_paths(""))
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "fix/consumer/resolved/model.alpha.chat.json").is_file()
    assert (tmp_path / "fix/consumer/resolved/role.user.json").is_file()


def test_output_path_can_come_from_an_environment_variable(tmp_path):
    paths = PATHS.replace("resolved/dev/", '"@{env.FIXTURE_ENV}-out/"')
    result, _ = resolve(tmp_path, mutate=_set_paths(paths))
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "fix/consumer/dev-out/model.alpha.chat.json").is_file()


def test_run_env_in_a_path_is_rejected(tmp_path):
    paths = PATHS.replace("resolved/dev/", "out/@{run.env}/")
    result, _ = resolve(tmp_path, mutate=_set_paths(paths))
    assert result.returncode == 1
    assert "output.path" in result.stderr and "@{run.env}" in result.stderr
    assert not (tmp_path / "fix/consumer/out").exists()


def test_unset_variable_in_a_path_names_the_setting(tmp_path):
    paths = PATHS.replace("resolved/dev/", '"@{env.NO_SUCH_ROOT}/"')
    result, _ = resolve(tmp_path, mutate=_set_paths(paths))
    assert result.returncode == 1
    assert "$NO_SUCH_ROOT" in result.stderr and "output.path" in result.stderr


def test_legacy_env_placeholder_in_a_path_is_rejected(tmp_path):
    paths = PATHS.replace("resolved/dev/", "resolved/{env}/")
    result, _ = resolve(tmp_path, mutate=_set_paths(paths))
    assert result.returncode == 1
    assert "output.path" in result.stderr and "@{env.NAME}" in result.stderr
    assert not (tmp_path / "fix/consumer/resolved/{env}").exists()


def test_former_endpoint_placeholders_pass_through(tmp_path):
    def mutate(consumer):
        group = consumer / "groups/dial-endpoint.yaml"
        group.write_text(
            group.read_text().replace(
                "http://dial.dial-@{env.FIXTURE_ENV}.svc/deployments/"
                "@{spec.overrideName}/chat",
                "http://dial.dial-{env}.svc/deployments/{spec.overrideName}/chat",
            )
        )

    result, out = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 0, result.stderr
    assert (
        read(out, "model.dial.alpha.chat.json")["endpoint"]
        == "http://dial.dial-{env}.svc/deployments/{spec.overrideName}/chat"
    )


def test_endpoint_template_key_is_rejected(tmp_path):
    def mutate(consumer):
        config = consumer / "config.yaml"
        config.write_text(config.read_text() + 'endpointTemplate: "https://x"\n')

    result, _ = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 1
    assert "'endpointTemplate' is no longer supported" in result.stderr
    assert "group fragment" in result.stderr


def test_secret_is_injected(resolved):
    assert (
        read(resolved, "model.alpha.chat.json")["upstreams"][0]["key"]
        == "fixture-secret"
    )


def test_unset_secret_is_fatal(tmp_path):
    result, _ = resolve(tmp_path, env={"FIXTURE_KEY": ""})
    # An empty value still counts as set; drop it entirely to test the failure.
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "resolve.py"),
            "--config",
            "config.yaml",
        ],
        cwd=tmp_path / "fix/consumer",
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    assert result.returncode == 1
    assert "env var $FIXTURE_KEY" in result.stderr


def test_field_reference_escape_and_passthrough(resolved):
    description = read(resolved, "model.alpha.chat.json")["description"]
    assert description == "Alpha (dev) / @{env.KEEP} / ${var.region} / {{ .Values.x }}"


def test_role_references_are_expanded_and_unset_env_is_fatal(tmp_path):
    def mutate(consumer):
        role = consumer / "resources/team/user-role.yaml"
        role.write_text(
            role.read_text().replace(
                "spec:", 'labels:\n  owner: "@{env.ROLE_ONLY}"\nspec:', 1
            )
        )

    result, _ = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 1
    assert "env var $ROLE_ONLY referenced by role user" in result.stderr


@pytest.mark.parametrize("fmt", ["yaml", "tf", "tf.json"])
def test_references_are_expanded_in_every_format(tmp_path, fmt):
    result, out = resolve(tmp_path, "--format", fmt)
    assert result.returncode == 0, result.stderr
    text = (out / f"model.alpha.chat.{fmt}").read_text()
    assert "Alpha (dev) / @{env.KEEP}" in text
    assert "@{spec" not in text and "fixture-secret" in text
    if fmt == "tf":
        assert "${var.region}" in text and "$${var.region}" not in text


def test_timestamp_stays_a_string(resolved):
    """The catalog's `displayVersion: 2025-08-07` must not become a date."""
    assert read(resolved, "model.alpha.chat.json")["displayVersion"] == "2025-08-07"


# --- env overrides ---------------------------------------------------------


def test_env_override_is_the_last_layer(resolved):
    alpha = read(resolved, "model.alpha.chat.json")
    assert alpha["displayName"] == "Alpha (dev)"
    assert alpha["userRoles"] == ["user"]


def test_override_with_the_earlier_api_version_is_rejected(tmp_path):
    def mutate(consumer):
        path = consumer / "resources/alpha-dev.yaml"
        path.write_text(
            path.read_text().replace(
                "catalog.dialx.ai/v1alpha1", "models.dialx.ai/v1alpha1"
            )
        )

    result, _ = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 1
    assert "apiVersion must be catalog.dialx.ai/v1alpha1" in result.stderr


# --- roles -----------------------------------------------------------------


def test_role_is_rendered_as_its_bare_spec(resolved):
    assert read(resolved, "role.user.json") == {
        "limits": {"alpha.chat": {"minute": 1000}},
        "costLimit": {"day": 50},
        "share": {"someapp": {"minute": 10}},
    }


def _role_file(consumer, name, body):
    path = consumer / f"resources/{name}.yaml"
    path.write_text(
        "apiVersion: catalog.dialx.ai/v1alpha1\nkind: Role\n"
        f"name: {name}\nmetadata:\n  path: {name}\n{body}"
    )


def test_role_strips_unlimited_limit_values(tmp_path):
    """'unlimited' is the implicit default; rendered roles should omit it to reduce noise."""

    def mutate(consumer):
        _role_file(
            consumer,
            "limits_test",
            """spec:
  limits:
    alpha.chat:
      minute: 1000
      day: unlimited
      week: unlimited
  costLimit:
    day: 50
""",
        )

    result, out = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 0, result.stderr
    data = read(out, "role.limits_test.json")
    # unlimited values are stripped, leaving only minute: 1000
    assert data["limits"] == {"alpha.chat": {"minute": 1000}}


def test_role_keeps_model_with_empty_limits_when_all_unlimited(tmp_path):
    """Models with all-unlimited limits render as {} to show they're tracked."""

    def mutate(consumer):
        _role_file(
            consumer,
            "all_unlimited",
            """spec:
  limits:
    alpha.chat:
      minute: unlimited
      day: unlimited
""",
        )

    result, out = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 0, result.stderr
    assert read(out, "role.all_unlimited.json")["limits"] == {"alpha.chat": {}}


@pytest.mark.parametrize(
    "find,replace,expected",
    [
        ("kind: Role", "kind: NotARole", "unknown kind 'NotARole'"),
        ("  costLimit:", "  costLimits:", "unknown fields: .spec.costLimits"),
        ("      minute: 1000", "      minute: -1", "non-negative integer"),
        ("  costLimit:\n    day: 50", "  costLimit:\n    day: -1", "costLimit.day"),
        ("name: user", "placement: x\nname: user", "unknown fields: .placement"),
    ],
)
def test_role_invariants_are_enforced(tmp_path, find, replace, expected):
    def mutate(consumer):
        path = consumer / "resources/team/user-role.yaml"
        path.write_text(path.read_text().replace(find, replace))

    result, _ = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 1, result.stdout
    assert expected in result.stderr


def test_role_limits_for_an_unresolved_model_are_kept_without_a_warning(tmp_path):
    def mutate(consumer):
        path = consumer / "resources/team/user-role.yaml"
        path.write_text(path.read_text().replace("    alpha.chat:", "    gamma.chat:"))

    result, out = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 0, result.stderr
    assert read(out, "role.user.json")["limits"] == {"gamma.chat": {"minute": 1000}}
    assert "reference roles" not in result.stderr and "no model" not in result.stderr


# --- CLI and version pinning ----------------------------------------------


def test_default_config_is_config_yaml_in_the_current_directory(tmp_path):
    result, out = resolve(tmp_path)
    assert result.returncode == 0, result.stderr
    assert (out / "model.alpha.chat.json").is_file()


def test_missing_default_config_names_the_path_and_flag(tmp_path):
    result, _ = resolve(tmp_path, mutate=lambda c: (c / "config.yaml").unlink())
    assert result.returncode == 1
    assert "no config.yaml in" in result.stderr and "--config" in result.stderr


def test_explicit_config_needs_no_config_yaml(tmp_path):
    def mutate(consumer):
        (consumer / "config.yaml").rename(consumer / "prod.yaml")

    result, out = resolve(tmp_path, "--config", "prod.yaml", mutate=mutate)
    assert result.returncode == 0, result.stderr
    assert "for prod.yaml" in result.stdout
    assert (out / "model.alpha.chat.json").is_file()


def test_paths_resolve_beside_the_config_file_from_another_directory(tmp_path):
    shutil.copytree(FIXTURES, tmp_path / "fix")
    consumer = tmp_path / "fix/consumer"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "resolve.py"),
            "--config",
            str(consumer / "config.yaml"),
        ],
        cwd=elsewhere,
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "FIXTURE_KEY": "k",
            "FIXTURE_ENV": "dev",
        },
    )
    assert result.returncode == 0, result.stderr
    assert (consumer / "resolved/dev/model.alpha.chat.json").is_file()
    assert not any(elsewhere.iterdir())


@pytest.mark.parametrize("flag", [["--env", "dev"], ["-e", "dev"]])
def test_env_flag_is_removed(tmp_path, flag):
    result, out = resolve(tmp_path, *flag)
    assert result.returncode == 1
    assert "--env was removed" in result.stderr and "--config" in result.stderr
    assert not out.exists()


def test_all_flag_is_removed(tmp_path):
    result, out = resolve(tmp_path, "--all")
    assert result.returncode == 1
    assert (
        "--all was removed" in result.stderr and "once per config file" in result.stderr
    )
    assert not out.exists()


def test_environments_section_is_rejected(tmp_path):
    def mutate(consumer):
        path = consumer / "config.yaml"
        path.write_text(path.read_text() + "environments:\n  dev: {}\n")

    result, out = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 1
    assert "'environments' was removed" in result.stderr
    assert "own config file" in result.stderr
    assert not out.exists()


def test_two_configs_resolve_two_environments(tmp_path):
    def mutate(consumer):
        config = consumer / "config.yaml"
        text = config.read_text()
        (consumer / "prod.yaml").write_text(
            text.replace("resolved/dev/", "resolved/prod/")
        )

    result, dev = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 0, result.stderr
    consumer = tmp_path / "fix/consumer"
    second = subprocess.run(
        [
            sys.executable,
            str(ROOT / "resolve.py"),
            "--config",
            "prod.yaml",
            "--format",
            "tf",
        ],
        cwd=consumer,
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "FIXTURE_KEY": "k",
            "FIXTURE_ENV": "prod",
        },
    )
    assert second.returncode == 0, second.stderr
    assert (dev / "model.alpha.chat.json").is_file()
    # the dial group's endpoint reads @{env.FIXTURE_ENV}
    assert (
        "dial-prod" in (consumer / "resolved/prod/model.dial.alpha.chat.tf").read_text()
    )


def test_matching_pin_runs(tmp_path):
    import resolve as resolver

    def mutate(consumer):
        path = consumer / "config.yaml"
        path.write_text(
            f"resolver:\n  ref: v{resolver.__version__}\n" + path.read_text()
        )

    result, _ = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("ref", ["v9.9.9", "main", "abc1234"])
def test_mismatched_pin_refuses_to_run(tmp_path, ref):
    def mutate(consumer):
        path = consumer / "config.yaml"
        path.write_text(f"resolver:\n  ref: {ref}\n" + path.read_text())

    result, out = resolve(tmp_path, mutate=mutate)
    assert result.returncode == 1
    assert f"config pins resolver {ref}" in result.stderr
    assert not out.exists(), "nothing should be written when the pin fails"


# --- output format ---------------------------------------------------------


def test_yaml_output_reloads_to_the_same_data(tmp_path):
    sys.path.insert(0, str(ROOT))
    import yamlcore

    _, json_out = resolve(tmp_path / "j")
    _, yaml_out = resolve(tmp_path / "y", "--format", "yaml")

    for path in sorted(json_out.rglob("*.json")):
        twin = yaml_out / path.relative_to(json_out).with_suffix(".yaml")
        assert yamlcore.load(twin) == json.loads(path.read_text())


# --- terraform formats -----------------------------------------------------


def test_tf_writes_one_hcl_file_per_model(tmp_path):
    result, out = resolve(tmp_path, "--format", "tf")
    assert result.returncode == 0, result.stderr
    assert {p.name for p in out.glob("model.*.tf")} == {
        "model.alpha.chat.tf",
        "model.beta.chat.tf",
        "model.dial.alpha.chat.tf",
    }


def test_tf_json_writes_one_json_file_per_model(tmp_path):
    result, out = resolve(tmp_path, "--format", "tf.json")
    assert result.returncode == 0, result.stderr
    assert {p.name for p in out.glob("model.*.tf.json")} == {
        "model.alpha.chat.tf.json",
        "model.beta.chat.tf.json",
        "model.dial.alpha.chat.tf.json",
    }


def test_tf_meta_fields_come_from_the_document(tmp_path):
    _, out = resolve(tmp_path, "--format", "tf")
    body = (out / "model.alpha.chat.tf").read_text()
    assert body.startswith('resource "aidial_model" "alpha_chat" {')
    # bucket is the document's metadata and path comes from the group's @{name};
    # fmt pads the `=` to align them. The provider computes `name`.
    assert re.search(r'^  bucket\s+= "platform"$', body, re.MULTILINE)
    assert re.search(r'^  path\s+= "alpha.chat"$', body, re.MULTILINE)
    assert not re.search(r"^  name\s+=", body, re.MULTILINE)


def test_tf_applies_the_same_merge_result_as_json(tmp_path):
    """Terraform output is a rendering of the resolved spec, not a second pipeline."""
    _, json_out = resolve(tmp_path / "j")
    _, tf_out = resolve(tmp_path / "t", "--format", "tf.json")

    for path in sorted(json_out.glob("model.*.json")):
        spec = json.loads(path.read_text())
        model_id = path.stem.removeprefix("model.")
        label = model_id.replace(".", "_").replace("-", "_")
        rendered = json.loads((tf_out / f"model.{model_id}.tf.json").read_text())
        attrs = rendered["resource"]["aidial_model"][label]
        # The env override, group merge and secret injection all survive.
        assert attrs["display_name"] == spec["displayName"]
        assert attrs["endpoint"] == spec["endpoint"]
        if spec.get("upstreams"):
            assert attrs["upstreams"][0]["endpoint"] == spec["upstreams"][0]["endpoint"]


def test_roles_now_support_terraform_format(tmp_path):
    """Roles are now rendered as Terraform resources just like models."""
    result, out = resolve(tmp_path, "--format", "tf")
    assert (out / "role.user.tf").exists()
    assert not list(out.glob("role.*.json"))
    assert "roles for config.yaml" in result.stdout and "(tf)" in result.stdout
    # costLimit renders as cost_limit like any other field.
    body = (out / "role.user.tf").read_text()
    assert "cost_limit" in body
    assert "costLimit" not in body


@pytest.mark.skipif(not shutil.which("terraform"), reason="terraform not installed")
def test_generated_hcl_is_terraform_fmt_canonical(tmp_path):
    """Generated files must survive a `terraform fmt` in CI without churn."""
    _, out = resolve(tmp_path, "--format", "tf")
    # terraform fmt rewrites a string that is only "${var.x}" to var.x, and the
    # renderer keeps interpolations as written, so the fixture key is left out.
    (out / "key.ci.tf").unlink()
    check = subprocess.run(
        ["terraform", "fmt", "-check", "-recursive", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert check.returncode == 0, f"not canonical:\n{check.stdout}"


# --- terraform.schema -------------------------------------------------------


def with_schema(location="../provider-schema.json", extra_spec=""):
    """Point the config at a schema, optionally adding spec to the alpha override."""

    def mutate(consumer):
        config = consumer / "config.yaml"
        body = config.read_text() + f"\nterraform:\n  schema: {location}\n"
        config.write_text(body)
        if extra_spec:
            override = consumer / "resources/alpha-dev.yaml"
            override.write_text(override.read_text() + extra_spec)

    return mutate


def test_schema_drives_terraform_output_end_to_end(tmp_path):
    spec = '  pricing:\n    cacheRead: "1e-7"\n'
    result, out = resolve(
        tmp_path, "--format", "tf", mutate=with_schema(extra_spec=spec)
    )
    assert result.returncode == 0, result.stderr
    assert "cache_read" in (out / "model.alpha.chat.tf").read_text()
    assert "does not describe" not in result.stderr

    result, out = resolve(
        tmp_path / "again",
        "--format",
        "tf.json",
        mutate=with_schema(extra_spec=spec),
    )
    assert result.returncode == 0, result.stderr
    document = json.loads((out / "model.alpha.chat.tf.json").read_text())
    pricing = document["resource"]["aidial_model"]["alpha_chat"]["pricing"]
    assert pricing == {"cache_read": {"rate": "1e-7"}}


def test_schema_covers_roles_and_keeps_limit_ids(tmp_path):
    result, out = resolve(tmp_path, "--format", "tf", mutate=with_schema())
    assert result.returncode == 0, result.stderr
    role = (out / "role.user.tf").read_text()
    assert "cost_limit" in role and "alpha.chat" in role


def test_unknown_spec_key_warns_once_but_still_renders(tmp_path):
    spec = "  brandNewField: 1\n"
    result, out = resolve(
        tmp_path, "--format", "tf", mutate=with_schema(extra_spec=spec)
    )
    assert result.returncode == 0, result.stderr
    assert "brand_new_field" in (out / "model.alpha.chat.tf").read_text()
    assert result.stderr.count("does not describe") == 1
    assert "aidial_model.brandNewField" in result.stderr


def test_unreadable_schema_is_a_hard_error_for_terraform_output(tmp_path):
    result, _ = resolve(tmp_path, "--format", "tf", mutate=with_schema("../nope.json"))
    assert result.returncode == 1
    assert "cannot read terraform.schema" in result.stderr


@pytest.mark.parametrize("fmt", ["json", "yaml"])
def test_schema_is_ignored_for_other_formats(tmp_path, fmt):
    result, out = resolve(tmp_path, "--format", fmt, mutate=with_schema("../nope.json"))
    assert result.returncode == 0, result.stderr
    assert (out / f"model.alpha.chat.{fmt}").exists()


def test_custom_header_auth_and_conditional_price_end_to_end(tmp_path):
    spec = (
        "  upstreams:\n"
        "    - endpoint: http://u\n"
        "      authType:\n"
        "        type: CUSTOM_HEADER\n"
        "        headerName: X-Api-Key\n"
        "  pricing:\n"
        "    unit: token\n"
        "    completion:\n"
        "      test: {field: promptTokens, operator: '>', value: 1000}\n"
        "      ifTrue: '0.2'\n"
        "      ifFalse: '0.1'\n"
    )
    result, out = resolve(
        tmp_path, "--format", "tf.json", mutate=with_schema(extra_spec=spec)
    )
    assert result.returncode == 0, result.stderr
    assert "does not describe" not in result.stderr
    document = json.loads((out / "model.alpha.chat.tf.json").read_text())
    body = document["resource"]["aidial_model"]["alpha_chat"]
    assert body["upstreams"][0]["auth_type"] == "CUSTOM_HEADER"
    assert body["upstreams"][0]["auth_header_name"] == "X-Api-Key"
    assert body["pricing"]["completion"]["if_true"] == "0.2"

    result, out = resolve(
        tmp_path / "plain", "--format", "json", mutate=with_schema(extra_spec=spec)
    )
    assert result.returncode == 0, result.stderr
    model = json.loads((out / "model.alpha.chat.json").read_text())
    assert model["upstreams"][0]["authType"]["headerName"] == "X-Api-Key"
