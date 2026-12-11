"""Apply resolver output to a real, local DIAL Core.

Opt-in: nothing here runs unless `DIAL_CORE_TEST_DIR` points at a consumer
project (a directory holding `config.yaml`, or the config file itself). The
project is copied to a scratch directory, resolved once per Terraform format
(`tf.json`, `tf`), applied to Core with the `epam/aidial` provider, read back
over Core's REST API and destroyed again. A second plan must be empty, and both
formats must produce the same state.

Settings, all environment variables:

| variable                  | default                                          |
| ------------------------- | ------------------------------------------------ |
| `DIAL_CORE_TEST_DIR`      | unset: the module is skipped                     |
| `DIAL_CORE_TEST_URL`      | `$TF_VAR_aidial_base_url`, else `http://host.docker.internal:8081` |
| `DIAL_CORE_TEST_API_KEY`  | `$TF_VAR_aidial_api_key`, else the demo key      |
| `DIAL_CORE_TEST_VERSION`  | the Core image tag pinned in `dial-core/docker-compose.yml` |
| `DIAL_CORE_TEST_OPENAPI`  | unset: fetch `docs/open_api_core.yaml` of the running version |
| `DIAL_CORE_TEST_CATALOG`  | unset: keep the project's `catalog.location` (else the resolver default) |
| `DIAL_CORE_TEST_CATALOG_REF` | unset: keep the project's `catalog.ref` |
| `DIAL_CORE_TEST_CATALOG_PATH` | unset: keep the project's `catalog.path` |
| `DIAL_CORE_TEST_CATALOG_TOKEN_ENV` | unset: keep the project's `catalog.tokenEnv` (default `CATALOG_TOKEN`) |

The catalog variables are written into the scratch copy of the config, so the
same project can be tested against any catalog; the token itself comes from the
environment variable the config names.

Core is the one from `dial-core/`, started on the host; the tests do not start containers, so
the Core version under test is whatever runs at the URL. Mismatches between
that, the expected version and the pin only warn. The OpenAPI document fetched
is the one of the *running* version, so the REST paths used are checked against
the contract of the Core actually tested.

The project is copied, so a relative `catalog.location` must stay inside it.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import warnings

import pytest
from ruamel.yaml import YAML

from ai_dial_catalog_resolver import terraform, yamlcore

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / "tests/.cache"
DEMO_KEY = "df54b7f3-12ff-4749-9ec9-e001e9d12650"
OPENAPI_URL = "https://raw.githubusercontent.com/epam/ai-dial-core/{version}/docs/open_api_core.yaml"
TF_FORMATS = ("tf.json", "tf")
# Terraform resource -> REST collection served by Core (see the OpenAPI document).
REST_SEGMENT = {
    "aidial_model": "models",
    "aidial_role": "roles",
    "aidial_key": "keys",
    "aidial_route": "routes",
    "aidial_catalog_schema": "catalog_schemas",
    "aidial_application_type_schema": "schemas",
    "aidial_application": "applications",
    "aidial_toolset": "toolsets",
    "aidial_interceptor": "interceptors",
    "aidial_translator": "translators",
    "aidial_alias": "aliases",
    "aidial_router": "routers",
    "aidial_package": "packages",
    "aidial_policy": "policies",
    "aidial_policy_assignment": "policy_assignments",
    "aidial_global_settings": "settings",
}
STATES = {}  # format -> applied state, filled by the `applied` fixture
# `reference` (provider 0.3.2) is a UUID Core generates each time it creates an
# Application or Interceptor, so two applies never agree on it.
VOLATILE = {"id", "created_at", "updated_at", "reference"}

PROJECT = os.environ.get("DIAL_CORE_TEST_DIR")
pytestmark = pytest.mark.skipif(not PROJECT, reason="DIAL_CORE_TEST_DIR is not set")


def core_url():
    return (
        os.environ.get("DIAL_CORE_TEST_URL")
        or os.environ.get("TF_VAR_aidial_base_url")
        or "http://host.docker.internal:8081"
    ).rstrip("/")


def api_key():
    return (
        os.environ.get("DIAL_CORE_TEST_API_KEY")
        or os.environ.get("TF_VAR_aidial_api_key")
        or DEMO_KEY
    )


def pinned_version():
    compose = (ROOT / "dial-core/docker-compose.yml").read_text()
    return re.search(r"epam/ai-dial-core:(\S+)", compose).group(1)


def http_get(path, *, authorized=True):
    request = urllib.request.Request(core_url() + path)
    if authorized:
        request.add_header("Api-Key", api_key())
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def run(cmd, cwd, env, *, ok=(0,)):
    result = subprocess.run(
        cmd, cwd=cwd, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode in ok, (
        f"{' '.join(map(str, cmd))} exited {result.returncode}\n"
        f"{result.stdout[-3000:]}\n{result.stderr[-3000:]}"
    )
    return result


CATALOG_OVERRIDES = {
    "DIAL_CORE_TEST_CATALOG": "location",
    "DIAL_CORE_TEST_CATALOG_REF": "ref",
    "DIAL_CORE_TEST_CATALOG_PATH": "path",
    "DIAL_CORE_TEST_CATALOG_TOKEN_ENV": "tokenEnv",
}


def override_catalog(config):
    """Write the catalog variables into the scratch copy of the config."""
    values = {
        key: os.environ[var]
        for var, key in CATALOG_OVERRIDES.items()
        if os.environ.get(var)
    }
    if not values:
        return
    yaml = YAML()
    document = yaml.load(config.read_text()) or {}
    document.setdefault("catalog", {}).update(values)
    with config.open("w") as handle:
        yaml.dump(document, handle)


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """A scratch copy of the external project, and its config file inside it."""
    source = pathlib.Path(PROJECT).expanduser().resolve()
    config = source if source.is_file() else source / "config.yaml"
    assert config.is_file(), f"no config file at {config}"
    root = config.parent
    copy = tmp_path_factory.mktemp("project") / "project"
    shutil.copytree(
        root,
        copy,
        ignore=shutil.ignore_patterns(".git", ".terraform", ".venv", "node_modules"),
    )
    override_catalog(copy / config.name)
    return copy / config.name


@pytest.fixture(scope="module")
def tf_env():
    env = dict(os.environ)
    env.update(
        TF_IN_AUTOMATION="1",
        TF_INPUT="0",
        TF_VAR_aidial_base_url=core_url(),
        TF_VAR_aidial_api_key=api_key(),
    )
    return env


def output_dir(config):
    settings = YAML(typ="safe").load(config.read_text()) or {}
    return config.parent / (settings.get("output", {}).get("path") or "resolved")


def resolve(config, fmt, env):
    out = output_dir(config)
    shutil.rmtree(out, ignore_errors=True)
    run(
        [
            sys.executable,
            "-m",
            "ai_dial_catalog_resolver",
            "-c",
            str(config),
            "-f",
            fmt,
        ],
        config.parent,
        env,
    )
    assert out.is_dir() and any(out.iterdir()), f"{fmt}: nothing written to {out}"
    return out


PROVIDER_BLOCK = f"""\
terraform {{
  required_providers {{
    aidial = {{
      source  = "{terraform.PROVIDER_SOURCE}"
      version = "= {terraform.PROVIDER_VERSION}"
    }}
  }}
}}

variable "aidial_base_url" {{
  type = string
}}

variable "aidial_api_key" {{
  type      = string
  sensitive = true
}}

provider "aidial" {{
  base_url = var.aidial_base_url
  api_key  = var.aidial_api_key
}}
"""


def state_values(workdir, env):
    shown = json.loads(run(["terraform", "show", "-json"], workdir, env).stdout)
    resources = shown.get("values", {}).get("root_module", {}).get("resources", [])
    return {
        # global settings have no `path`: Core's is always `global`
        (r["type"], r["values"]["bucket"], r["values"].get("path", "global")): {
            k: v for k, v in r["values"].items() if k not in VOLATILE
        }
        for r in resources
    }


@pytest.fixture(scope="module", params=TF_FORMATS)
def applied(request, project, tf_env):
    """Resolve in one Terraform format, apply it to Core, destroy it afterwards."""
    fmt = request.param
    out = resolve(project, fmt, tf_env)
    (out / "aidial_provider.tf").write_text(PROVIDER_BLOCK)
    run(["terraform", "init", "-input=false"], out, tf_env)
    completed = False
    try:
        run(["terraform", "apply", "-auto-approve", "-input=false"], out, tf_env)
        STATES[fmt] = state_values(out, tf_env)
        completed = True
        yield fmt, out, STATES[fmt]
    finally:
        # After a failed apply, clean up what got created without hiding the failure.
        run(
            ["terraform", "destroy", "-auto-approve", "-input=false"],
            out,
            tf_env,
            ok=(0,) if completed else (0, 1),
        )


@pytest.fixture(scope="module")
def running_version():
    status, body = http_get("/version", authorized=False)
    assert status == 200, f"{core_url()}/version answered {status}: {body}"
    return body.strip()


def test_core_version(running_version):
    expected = os.environ.get("DIAL_CORE_TEST_VERSION") or pinned_version()
    pin = pinned_version()
    if running_version != expected:
        warnings.warn(
            f"Core at {core_url()} runs {running_version}, but {expected} is expected "
            "(DIAL_CORE_TEST_VERSION, else the dial-core/docker-compose.yml pin)",
            stacklevel=1,
        )
    if expected != pin:
        warnings.warn(
            f"expected Core version {expected} differs from the pin {pin} in "
            "dial-core/docker-compose.yml",
            stacklevel=1,
        )


@pytest.fixture(scope="module")
def openapi_paths(running_version):
    """REST paths of the Core OpenAPI document for the version actually running."""
    override = os.environ.get("DIAL_CORE_TEST_OPENAPI")
    if override:
        document = pathlib.Path(override).read_text()
    else:
        cached = CACHE / f"core-openapi-{running_version}.yaml"
        if not cached.exists():
            try:
                with urllib.request.urlopen(
                    OPENAPI_URL.format(version=running_version), timeout=60
                ) as response:
                    CACHE.mkdir(exist_ok=True)
                    cached.write_bytes(response.read())
            except (urllib.error.URLError, OSError) as error:
                warnings.warn(
                    f"no OpenAPI document for Core {running_version}: {error}",
                    stacklevel=1,
                )
                pytest.skip("OpenAPI document unavailable")
        document = cached.read_text()
    return set(YAML(typ="safe").load(document)["paths"])


def test_applied_resources_exist_in_core(applied, openapi_paths):
    fmt, _, state = applied
    assert state, f"{fmt}: nothing was applied"
    for kind, bucket, path in state:
        segment = REST_SEGMENT[kind]
        assert f"/v1/{segment}/{{bucket}}/{{path}}" in {
            re.sub(r"\{[a-z_]*path\}$", "{path}", path) for path in openapi_paths
        }, f"Core's OpenAPI document has no /v1/{segment}/{{bucket}}/{{path}}"
        status, body = http_get(f"/v1/{segment}/{bucket}/{path}")
        assert status == 200, f"{kind} {bucket}/{path}: Core answered {status}: {body}"


def test_second_plan_is_empty(applied, tf_env):
    _, out, _ = applied
    # 0 = no changes, 2 = changes: output that does not round-trip through Core.
    run(["terraform", "plan", "-detailed-exitcode", "-input=false"], out, tf_env)


def canonical(value):
    """Parse JSON-encoded strings (role limits, catalog schemas) and recurse.

    `tf` writes them with `jsonencode` (compact, keys sorted), `tf.json` as
    literal strings in catalog order; only the encoding differs, not the value.
    """
    if isinstance(value, dict):
        return {k: canonical(v) for k, v in value.items()}
    if isinstance(value, list):
        return [canonical(v) for v in value]
    if isinstance(value, str) and value[:1] in "{[":
        try:
            return canonical(json.loads(value))
        except ValueError:
            pass
    return value


def test_formats_apply_identically():
    """tf and tf.json must produce the same resources, with the same values."""
    if set(STATES) != set(TF_FORMATS):
        pytest.skip("needs both formats applied in this run")
    hcl, tfjson = canonical(STATES["tf"]), canonical(STATES["tf.json"])
    differing = {
        (resource, attribute): (
            hcl[resource].get(attribute),
            tfjson[resource].get(attribute),
        )
        for resource in hcl.keys() & tfjson.keys()
        for attribute in hcl[resource].keys() | tfjson[resource].keys()
        if hcl[resource].get(attribute) != tfjson[resource].get(attribute)
    }
    assert hcl.keys() == tfjson.keys(), "the formats applied different resources"
    assert not differing, f"attributes differ between tf and tf.json: {differing}"


def test_json_and_yaml_agree(project, tf_env):
    """The non-Terraform formats carry the same documents (Core-only kinds too)."""
    loaded = {}
    for fmt in ("json", "yaml"):
        out = resolve(project, fmt, tf_env)
        loaded[fmt] = {
            p.name.rsplit(".", 1)[0]: (
                json.loads(p.read_text())
                if fmt == "json"
                else yamlcore.loads(p.read_text())
            )
            for p in sorted(out.iterdir())
            if p.suffix == f".{fmt}"
        }
    assert loaded["json"], "no json output"
    assert loaded["json"] == loaded["yaml"]


# --- required properties of the authoring schemas ---------------------------

PROBE = ROOT / "tests/fixtures/core-probe.json"
ADMIN_SEGMENT = {"Model": "models", "Role": "roles", "Key": "keys", "Route": "routes"}


def admin_validate(kind, spec):
    """Core's verdict (`VALID`/`FAILED`) on one manifest."""
    manifest = {
        "kind": kind,
        "name": f"{ADMIN_SEGMENT[kind]}/platform/probe",
        "spec": spec,
    }
    request = urllib.request.Request(
        core_url() + "/v1/admin/validate",
        json.dumps({"manifests": [manifest]}).encode(),
        {"Api-Key": api_key(), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.load(response)
    except urllib.error.HTTPError as error:
        body = json.load(error)
    return body["results"][0]["status"]


@pytest.mark.parametrize(
    "case",
    json.loads(PROBE.read_text())["cases"],
    ids=lambda case: f"{case['kind']}-{json.dumps(case['spec'])}",
)
def test_required_properties_agree_with_core(case, running_version):
    """The overlay's `required` lists are what Core (or the provider) needs."""
    from ai_dial_catalog_resolver import schemas

    assert admin_validate(case["kind"], case["spec"]) == case["core"]
    document = {
        "apiVersion": "catalog.dialx.ai/v1alpha1",
        "kind": case["kind"],
        "name": "probe",
        "metadata": {"path": "probe"},
        "spec": case["spec"],
    }
    assert (schemas.check(case["kind"].lower(), document) == []) == case["schema"]
