"""apply.py against Core's own contract.

Two checks, both reading the pinned Core version (`dial-core/docker-compose.yml`):

- the drift test compares every kind's REST collection with that version's
  OpenAPI document (cached in `tests/.cache/`, skipped when it cannot be had);
- the live test pushes to a running Core and reads the resources back. It is
  opt-in: set `DIAL_CORE_TEST_APPLY=1` (and, if Core is not at
  `http://host.docker.internal:8081`, `DIAL_CORE_TEST_URL` / `DIAL_CORE_TEST_API_KEY`).
"""

import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request
import warnings

import pytest
from ruamel.yaml import YAML

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import apply
import kinds

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / "tests/.cache"
DEMO_KEY = "df54b7f3-12ff-4749-9ec9-e001e9d12650"
OPENAPI_URL = "https://raw.githubusercontent.com/epam/ai-dial-core/{version}/docs/open_api_core.yaml"


def pinned_version():
    compose = (ROOT / "dial-core/docker-compose.yml").read_text()
    return re.search(r"epam/ai-dial-core:(\S+)", compose).group(1)


@pytest.fixture(scope="module")
def openapi_paths():
    version = pinned_version()
    override = os.environ.get("DIAL_CORE_TEST_OPENAPI")
    if override:
        document = pathlib.Path(override).read_text()
    else:
        cached = CACHE / f"core-openapi-{version}.yaml"
        if not cached.exists():
            try:
                with urllib.request.urlopen(
                    OPENAPI_URL.format(version=version), timeout=60
                ) as response:
                    CACHE.mkdir(exist_ok=True)
                    cached.write_bytes(response.read())
            except (urllib.error.URLError, OSError) as error:
                warnings.warn(
                    f"no OpenAPI document for Core {version}: {error}", stacklevel=1
                )
                pytest.skip("OpenAPI document unavailable")
        document = cached.read_text()
    return YAML(typ="safe").load(document)["paths"]


@pytest.mark.parametrize("kind", kinds.KINDS, ids=lambda kind: kind.name)
def test_kind_collection_is_a_put_endpoint_of_the_pinned_core(kind, openapi_paths):
    pattern = re.compile(rf"/v1/{kind.collection}/\{{bucket\}}/\{{\w+\}}")
    matches = [path for path in openapi_paths if pattern.fullmatch(path)]
    assert matches, (
        f"Core's OpenAPI document has no /v1/{kind.collection}/{{bucket}}/..."
    )
    assert "put" in openapi_paths[matches[0]], f"{matches[0]} has no PUT"


def test_admin_apply_batch_exists(openapi_paths):
    assert "post" in openapi_paths[apply.APPLY_PATH]


# Kinds Core's admin apply batch does not take (checked live on Core 0.50.1:
# `Unknown kind: Alias`); they can only be pushed with a per-resource PUT.
NOT_IN_BATCH = {"Alias"}


def test_manifest_kinds_exist_in_the_batch_contract(openapi_paths):
    # The batch names the kinds as in the registry, except ApplicationTypeSchema.
    path = CACHE / f"core-openapi-{pinned_version()}.yaml"
    if not path.exists():
        pytest.skip("OpenAPI document not cached")
    text = path.read_text()

    def listed(kind):
        manifest = apply.MANIFEST_KINDS.get(kind.name, kind.name)
        pattern = rf"^\s+{manifest}: \"#/components/schemas/Admin"
        return re.search(pattern, text, re.MULTILINE) is not None

    for kind in kinds.KINDS:
        if kind.name in NOT_IN_BATCH:
            # Fails when Core starts taking it: drop it from NOT_IN_BATCH then.
            assert not listed(kind), f"{kind.name} is now in Core's batch contract"
        else:
            assert listed(kind), f"{kind.name} is missing from Core's batch contract"


# --- live Core ---------------------------------------------------------------

LIVE = os.environ.get("DIAL_CORE_TEST_APPLY")


def core_settings():
    return apply.Settings(
        url=(
            os.environ.get("DIAL_CORE_TEST_URL") or "http://host.docker.internal:8081"
        ),
        api_key=os.environ.get("DIAL_CORE_TEST_API_KEY") or DEMO_KEY,
    )


def core_request(settings, method, path):
    request = urllib.request.Request(
        settings.url.rstrip("/") + path,
        method=method,
        headers={"Api-Key": settings.api_key},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


@pytest.mark.skipif(not LIVE, reason="DIAL_CORE_TEST_APPLY is not set")
def test_push_to_a_running_core_and_read_back():
    settings = core_settings()
    role = apply.Resource(
        kinds.ROLE,
        "zz-apply-test",
        {"limits": {}},
        "platform",
        "zz-apply-test",
        "roles/platform/zz-apply-test",
    )
    model = apply.Resource(
        kinds.MODEL,
        "zz-apply-test",
        {
            "type": "chat",
            "endpoint": "http://localhost/chat",
            "userRoles": ["zz-apply-test"],
        },
        "platform",
        "zz-apply-test",
        "zz-apply-test",
    )
    plan = apply.order([model, role])
    try:
        for _ in range(2):  # the second run must converge
            result = apply.push(plan, settings)
            assert result.ok, apply.report(result, settings)
        for resource in plan:
            status = core_request(settings, "GET", f"/v1/{resource.location}")
            assert status == 200, f"{resource.label}: Core answered {status}"
    finally:
        for resource in plan:
            core_request(settings, "DELETE", f"/v1/{resource.location}")


def core_post(settings, path, document):
    request = urllib.request.Request(
        settings.url.rstrip("/") + path,
        data=json.dumps(document).encode(),
        method="POST",
        headers={"Api-Key": settings.api_key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def core_put(settings, path, document):
    request = urllib.request.Request(
        settings.url.rstrip("/") + path,
        data=json.dumps(document).encode(),
        method="PUT",
        headers={"Api-Key": settings.api_key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def core_get_json(settings, path):
    request = urllib.request.Request(
        settings.url.rstrip("/") + path, headers={"Api-Key": settings.api_key}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


@pytest.mark.skipif(not LIVE, reason="DIAL_CORE_TEST_APPLY is not set")
def test_core_names_a_model_by_its_path_not_its_body_name():
    # Learned from Core 0.49.4: the URL path is the identity, and Core writes its
    # own `name` (the path's last segment) whatever the body says.
    settings = core_settings()
    path = "/v1/models/platform/zz-identity"
    model = {"type": "chat", "endpoint": "http://localhost/chat", "name": "zz-other"}
    try:
        assert core_put(settings, path, model) == 200
        stored = core_get_json(settings, path)
        assert stored["name"] == "zz-identity"
        assert core_request(settings, "GET", "/v1/models/platform/zz-other") == 404
        assert core_request(settings, "DELETE", "/v1/models/platform/zz-other") == 404
    finally:
        core_request(settings, "DELETE", path)


@pytest.mark.skipif(not LIVE, reason="DIAL_CORE_TEST_APPLY is not set")
def test_core_refuses_a_slash_in_a_path_so_the_resolver_does_too():
    settings = core_settings()
    model = {"type": "chat", "endpoint": "http://localhost/chat"}
    assert core_put(settings, "/v1/models/platform/zz-ns/gpt", model) == 400
    assert core_put(settings, "/v1/models/platform/zz-ns%2Fgpt", model) == 400


@pytest.mark.skipif(not LIVE, reason="DIAL_CORE_TEST_APPLY is not set")
def test_admin_batch_stores_by_the_path_in_its_name():
    settings = core_settings()
    spec = {"type": "chat", "endpoint": "http://localhost/chat", "name": "zz-spec"}
    manifests = {
        "manifests": [
            {"kind": "Model", "name": "models/platform/zz-batch", "spec": spec}
        ]
    }
    try:
        status, body = core_post(settings, apply.APPLY_PATH, manifests)
        assert status == 200, body
        assert core_request(settings, "GET", "/v1/models/platform/zz-batch") == 200
        assert core_request(settings, "GET", "/v1/models/platform/zz-spec") == 404
    finally:
        core_request(settings, "DELETE", "/v1/models/platform/zz-batch")


@pytest.mark.skipif(not LIVE, reason="DIAL_CORE_TEST_APPLY is not set")
def test_admin_batch_refuses_a_name_without_its_collection():
    settings = core_settings()
    manifests = {
        "manifests": [
            {
                "kind": "Model",
                "name": "zz-bare",
                "spec": {"type": "chat", "endpoint": "http://localhost/chat"},
            }
        ]
    }
    status, _ = core_post(settings, apply.APPLY_PATH, manifests)
    assert status == 422
    assert core_request(settings, "GET", "/v1/models/platform/zz-bare") == 404
