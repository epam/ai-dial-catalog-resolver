"""Pushing resolved documents to a DIAL Core: ordering, transports, failures.

Nothing here talks to a real Core: a fake server on localhost records every
request and answers from a script. `tests/test_core_integration.py` is the
opt-in test against the real thing.
"""

import dataclasses
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_pipeline import resolve as run_resolver

from ai_dial_catalog_resolver import apply, kinds, resolve

KEY = "s3cret-api-key"
TOKEN = "eyJ.s3cret.token"


# --- fake Core ---------------------------------------------------------------


class FakeCore:
    """Records requests; `script` maps (method, path) to a list of answers."""

    def __init__(self):
        self.requests = []
        self.script = {}
        core = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                core.requests.append(
                    (self.command, self.path, dict(self.headers), json.loads(body))
                )
                answers = core.script.get((self.command, self.path))
                if answers:
                    answer = answers.pop(0) if len(answers) > 1 else answers[0]
                else:
                    answer = (200, {"name": self.path.rsplit("/", 1)[-1]})
                status, payload = answer[:2]
                text = payload if isinstance(payload, str) else json.dumps(payload)
                self.send_response(status)
                if len(answer) > 2:
                    self.send_header("Location", answer[2])
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(text.encode())))
                self.end_headers()
                self.wfile.write(text.encode())

            do_PUT = do_POST = _answer

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def paths(self):
        return [(method, path) for method, path, _, _ in self.requests]


@pytest.fixture
def core():
    fake = FakeCore()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def settings(core, **overrides):
    return apply.Settings(url=core.url, api_key=KEY, **overrides)


def resource(kind, name, spec=None, bucket="platform", path=None):
    return apply.Resource(
        kind=kind,
        name=name,
        spec=spec if spec is not None else {},
        bucket=bucket,
        path=path or name,
    )


def names(plan):
    return [(item.kind.name, item.name) for item in plan]


def no_sleep(_):
    pass


# --- ordering ----------------------------------------------------------------


def test_role_comes_before_what_refers_to_it():
    plan = apply.order(
        [
            resource(kinds.MODEL, "m", {"userRoles": ["viewer"]}),
            resource(kinds.ROUTE, "r", {"userRoles": ["viewer"]}),
            resource(kinds.KEY, "k", {"roles": ["viewer"]}),
            resource(kinds.ROLE, "viewer"),
        ]
    )
    assert names(plan) == [
        ("Role", "viewer"),
        ("Key", "k"),
        ("Model", "m"),
        ("Route", "r"),
    ]


def test_a_role_is_found_by_its_effective_name_too():
    plan = apply.order(
        [
            resource(kinds.MODEL, "m", {"userRoles": ["roles/platform/viewer"]}),
            resource(kinds.ROLE, "viewer"),
        ]
    )
    assert names(plan)[0] == ("Role", "viewer")
    assert plan[1].deps == {("Role", "viewer")}


def test_catalog_schema_is_found_by_its_id():
    schema = resource(kinds.CATALOG_SCHEMA, "s", {"$id": "https://x/s"})
    model = resource(kinds.MODEL, "a", {"catalogSchemaId": "https://x/s"})
    assert names(apply.order([model, schema])) == [
        ("CatalogSchema", "s"),
        ("Model", "a"),
    ]


def test_ties_are_broken_by_kind_then_name():
    plan = apply.order(
        [
            resource(kinds.ROUTE, "a"),
            resource(kinds.MODEL, "z"),
            resource(kinds.MODEL, "b"),
            resource(kinds.APPLICATION, "app"),
            resource(kinds.KEY, "k"),
            resource(kinds.ROLE, "r"),
            resource(kinds.CATALOG_SCHEMA, "s", {"$id": "id-s"}),
        ]
    )
    assert names(plan) == [
        ("CatalogSchema", "s"),
        ("Role", "r"),
        ("Key", "k"),
        ("Model", "b"),
        ("Model", "z"),
        ("Route", "a"),
        ("Application", "app"),
    ]


def test_order_does_not_depend_on_input_order():
    items = [resource(kinds.MODEL, name) for name in "dcba"]
    assert names(apply.order(items)) == names(apply.order(items[::-1]))


def test_a_reference_outside_the_run_is_not_checked():
    plan = apply.order([resource(kinds.MODEL, "m", {"userRoles": ["elsewhere"]})])
    assert names(plan) == [("Model", "m")]
    assert plan[0].deps == frozenset()


def test_an_alias_follows_the_deployment_it_targets():
    items = [
        resource(kinds.ALIAS, "fast", {"target": {"path": "models/gpt"}}),
        resource(kinds.MODEL, "gpt"),
    ]
    plan = apply.order(items)
    assert names(plan) == [("Model", "gpt"), ("Alias", "fast")]
    assert plan[1].deps == frozenset({("Model", "gpt")})


def test_an_alias_to_a_model_outside_the_run_is_not_checked():
    plan = apply.order(
        [resource(kinds.ALIAS, "fast", {"target": {"path": "models/x"}})]
    )
    assert plan[0].deps == frozenset()


def test_a_reference_cycle_is_an_error_naming_it():
    peer = dataclasses.replace(
        kinds.MODEL,
        references=(kinds.Reference("peer", "Model"),),
        link_values=lambda spec, name, effective: [name],
    )
    with pytest.raises(apply.ApplyError) as error:
        apply.order(
            [
                resource(peer, "a", {"peer": "b"}),
                resource(peer, "b", {"peer": "a"}),
                resource(peer, "c"),
            ]
        )
    message = str(error.value)
    assert "cycle" in message
    assert "Model 'a'" in message and "Model 'b'" in message
    assert "'c'" not in message


# --- plan --------------------------------------------------------------------


def test_dry_run_lists_method_url_and_resource_only(core):
    plan = apply.order(
        [
            resource(kinds.MODEL, "m", {"apiKey": "model-secret"}),
            resource(kinds.ROLE, "r"),
        ]
    )
    text = "\n".join(apply.describe_plan(plan, settings(core, dry_run=True)))
    assert f"PUT {core.url}/v1/roles/platform/r" in text
    assert f"PUT {core.url}/v1/models/platform/m" in text
    assert text.index("roles/platform/r") < text.index("models/platform/m")
    assert "model-secret" not in text and KEY not in text
    assert core.requests == []


# --- PUT transport -----------------------------------------------------------


def test_each_resource_is_a_put_of_its_spec_with_the_api_key(core):
    plan = apply.order([resource(kinds.MODEL, "m", {"type": "chat"}, path="m/x y")])
    result = apply.push(plan, settings(core), sleep=no_sleep)
    assert result.ok and len(result.applied) == 1
    ((method, path, headers, body),) = core.requests
    assert (method, path) == ("PUT", "/v1/models/platform/m/x%20y")
    assert headers["Api-Key"] == KEY
    assert body == {"type": "chat"}


def test_repeat_run_converges(core):
    plan = apply.order([resource(kinds.ROLE, "r")])
    assert apply.push(plan, settings(core), sleep=no_sleep).ok
    assert apply.push(plan, settings(core), sleep=no_sleep).ok
    assert core.paths() == [("PUT", "/v1/roles/platform/r")] * 2


def test_transient_status_is_retried_up_to_three_times(core):
    path = ("PUT", "/v1/roles/platform/r")
    core.script[path] = [(503, "busy"), (502, "busy"), (200, {"name": "r"})]
    sleeps = []
    result = apply.push(
        apply.order([resource(kinds.ROLE, "r")]), settings(core), sleep=sleeps.append
    )
    assert result.ok
    assert core.paths() == [path] * 3
    assert len(sleeps) == 2


def test_retries_stop_after_three(core):
    core.script[("PUT", "/v1/roles/platform/r")] = [(503, "busy")]
    result = apply.push(
        apply.order([resource(kinds.ROLE, "r")]), settings(core), sleep=no_sleep
    )
    assert len(core.requests) == 4
    assert result.failed and "HTTP 503" in result.failed[0][1]


def test_other_errors_are_not_retried(core):
    core.script[("PUT", "/v1/roles/platform/r")] = [(400, {"error": "bad role"})]
    result = apply.push(
        apply.order([resource(kinds.ROLE, "r")]), settings(core), sleep=no_sleep
    )
    assert len(core.requests) == 1
    assert result.failed[0][1] == "HTTP 400: bad role"


def test_a_redirect_is_not_followed(core):
    core.script[("PUT", "/v1/roles/platform/r")] = [(302, "", "http://127.0.0.1:1/x")]
    result = apply.push(
        apply.order([resource(kinds.ROLE, "r")]), settings(core), sleep=no_sleep
    )
    assert result.failed and "HTTP 302" in result.failed[0][1]
    assert len(core.requests) == 1


# --- failures ----------------------------------------------------------------


def test_failure_skips_dependents_and_continues_with_the_rest(core):
    core.script[("PUT", "/v1/roles/platform/bad")] = [(400, {"error": "no"})]
    plan = apply.order(
        [
            resource(kinds.ROLE, "bad"),
            resource(kinds.KEY, "k", {"roles": ["bad"]}),
            resource(kinds.MODEL, "m", {"userRoles": ["bad"]}),
            resource(kinds.ROLE, "good"),
            resource(kinds.MODEL, "free", {"userRoles": ["good"]}),
        ]
    )
    result = apply.push(plan, settings(core), sleep=no_sleep)
    assert [r.name for r in result.applied] == ["good", "free"]
    assert [r.name for r, _ in result.failed] == ["bad"]
    assert sorted(r.name for r, _ in result.skipped) == ["k", "m"]
    assert not result.ok
    sent = [path for _, path in core.paths()]
    assert "/v1/keys/platform/k" not in sent and "/v1/models/platform/m" not in sent


def test_skipping_is_transitive(core):
    core.script[("PUT", "/v1/catalog_schemas/platform/s")] = [(400, "no")]
    chain = dataclasses.replace(
        kinds.MODEL,
        references=(kinds.Reference("catalog_schema_id", "CatalogSchema"),),
    )
    plan = apply.order(
        [
            resource(kinds.CATALOG_SCHEMA, "s", {"$id": "id-s"}),
            resource(chain, "m", {"catalogSchemaId": "id-s"}),
            resource(
                dataclasses.replace(
                    kinds.ROUTE,
                    references=(kinds.Reference("model", "Role"),),
                ),
                "r",
                {"model": "viewer"},
            ),
            resource(kinds.ROLE, "viewer"),
        ]
    )
    result = apply.push(plan, settings(core), sleep=no_sleep)
    assert [r.name for r, _ in result.failed] == ["s"]
    assert [r.name for r, _ in result.skipped] == ["m"]


def test_summary_lists_applied_failed_and_skipped(core):
    core.script[("PUT", "/v1/roles/platform/bad")] = [(400, {"error": "no"})]
    plan = apply.order(
        [resource(kinds.ROLE, "bad"), resource(kinds.KEY, "k", {"roles": ["bad"]})]
    )
    result = apply.push(plan, settings(core), sleep=no_sleep)
    text = "\n".join(apply.report(result, settings(core)))
    assert "Applied 0" in text
    assert "Failed 1:" in text and "Role 'bad': HTTP 400: no" in text
    assert "Skipped 1:" in text and "Key 'k': depends on Role 'bad'" in text


def test_unreachable_core_fails_the_first_and_skips_the_rest():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = apply.Settings(url=f"http://127.0.0.1:{port}", api_key=KEY, timeout=2)
    sleeps = []
    plan = apply.order([resource(kinds.ROLE, "a"), resource(kinds.ROLE, "b")])
    result = apply.push(plan, config, sleep=sleeps.append)
    assert [r.name for r, _ in result.failed] == ["a"]
    assert [r.name for r, _ in result.skipped] == ["b"]
    assert len(sleeps) == 3
    assert KEY not in "\n".join(apply.report(result, config))


def test_the_api_key_never_reaches_the_report(core):
    core.script[("PUT", "/v1/roles/platform/r")] = [(400, {"error": f"got {KEY}"})]
    result = apply.push(
        apply.order([resource(kinds.ROLE, "r", {"limits": {}})]),
        settings(core),
        sleep=no_sleep,
    )
    text = "\n".join(apply.report(result, settings(core)))
    assert KEY not in text and "***" in text


# --- bearer token ------------------------------------------------------------


def token_settings(core, **overrides):
    return apply.Settings(url=core.url, bearer_token=TOKEN, **overrides)


def test_a_bearer_token_is_sent_as_authorization_without_an_api_key(core):
    plan = apply.order([resource(kinds.ROLE, "r")])
    assert apply.push(plan, token_settings(core), sleep=no_sleep).ok
    ((_, _, headers, _),) = core.requests
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert "Api-Key" not in headers


def test_the_batch_fallback_uses_the_bearer_token_too(core):
    core.script[("PUT", "/v1/roles/platform/r")] = [(404, "not found")]
    core.script[("POST", "/v1/admin/apply")] = [(200, {"applied": 1, "failed": 0})]
    plan = apply.order([resource(kinds.ROLE, "r")])
    apply.push(plan, token_settings(core), sleep=no_sleep)
    assert [m for m, _, _, _ in core.requests] == ["PUT", "POST"]
    for _, _, headers, _ in core.requests:
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        assert "Api-Key" not in headers


def test_the_bearer_token_never_reaches_the_report(core):
    core.script[("PUT", "/v1/roles/platform/r")] = [
        (401, {"error": f"bad Bearer {TOKEN}"})
    ]
    config = token_settings(core)
    result = apply.push(
        apply.order([resource(kinds.ROLE, "r", {"limits": {}})]),
        config,
        sleep=no_sleep,
    )
    text = "\n".join(apply.report(result, config))
    assert TOKEN not in text and "***" in text


def test_settings_need_exactly_one_credential():
    with pytest.raises(apply.ApplyError):
        apply.Settings(url="http://x")
    with pytest.raises(apply.ApplyError):
        apply.Settings(url="http://x", api_key=KEY, bearer_token=TOKEN)


def test_plain_http_to_a_remote_host_warns_for_a_token_too():
    (warning,) = apply.warnings_for(
        apply.Settings(url="http://dial.example.com", bearer_token=TOKEN)
    )
    assert "plain http" in warning and TOKEN not in warning


# --- batch fallback ----------------------------------------------------------


def test_missing_endpoint_sends_the_whole_run_to_the_batch(core):
    core.script[("PUT", "/v1/roles/platform/r")] = [(404, "not found")]
    batch = ("POST", "/v1/admin/apply")
    core.script[batch] = [
        (
            200,
            {
                "applied": 3,
                "failed": 0,
                "results": [
                    {"entityId": "roles/platform/r", "status": "APPLIED"},
                    {"entityId": "models/platform/m", "status": "APPLIED"},
                    {"entityId": "schemas/platform/t", "status": "APPLIED_INVALID"},
                ],
            },
        )
    ]
    plan = apply.order(
        [
            resource(kinds.ROLE, "r"),
            resource(kinds.MODEL, "m", {"type": "chat"}),
            resource(kinds.APPLICATION_TYPE_SCHEMA, "t", {"$id": "t"}),
        ]
    )
    result = apply.push(plan, settings(core), sleep=no_sleep)
    assert result.ok and len(result.applied) == 3
    assert core.paths() == [("PUT", "/v1/roles/platform/r"), batch]
    manifests = core.requests[1][3]["manifests"]
    assert [(m["kind"], m["name"]) for m in manifests] == [
        ("Role", "roles/platform/r"),
        ("Model", "models/platform/m"),
        ("Schema", "schemas/platform/t"),
    ]
    assert manifests[1]["spec"] == {"type": "chat"}


def test_batch_verdicts_are_read_per_entity(core):
    core.script[("PUT", "/v1/roles/platform/a")] = [(405, "no")]
    core.script[("POST", "/v1/admin/apply")] = [
        (
            422,
            {
                "applied": 0,
                "failed": 1,
                "results": [
                    {
                        "entityId": "roles/platform/a",
                        "status": "FAILED",
                        "error": "bad",
                    },
                    {"entityId": "roles/platform/b", "status": "SKIPPED"},
                ],
            },
        )
    ]
    plan = apply.order([resource(kinds.ROLE, "a"), resource(kinds.ROLE, "b")])
    result = apply.push(plan, settings(core), sleep=no_sleep)
    assert result.failed[0][1] == "bad"
    assert [r.name for r, _ in result.skipped] == ["b"]


def test_a_missing_endpoint_after_the_first_request_is_just_a_failure(core):
    core.script[("PUT", "/v1/roles/platform/b")] = [(404, "gone")]
    plan = apply.order([resource(kinds.ROLE, "a"), resource(kinds.ROLE, "b")])
    result = apply.push(plan, settings(core), sleep=no_sleep)
    assert [r.name for r in result.applied] == ["a"]
    assert [r.name for r, _ in result.failed] == ["b"]
    assert ("POST", "/v1/admin/apply") not in core.paths()


# --- warnings ----------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8081",
        "http://core:8080",
        "http://host.docker.internal:8081",
        "http://127.0.0.1:1",
    ],
)
def test_plain_http_to_a_local_host_is_quiet(url):
    assert apply.warnings_for(apply.Settings(url=url, api_key=KEY)) == []


def test_plain_http_to_a_remote_host_warns():
    (warning,) = apply.warnings_for(
        apply.Settings(url="http://dial.example.com", api_key=KEY)
    )
    assert warning.startswith("apply.url uses plain http to dial.example.com:")


def test_insecure_warns_for_https_only():
    https = apply.Settings(url="https://x.example.com", api_key=KEY, insecure=True)
    http = apply.Settings(url="http://localhost", api_key=KEY, insecure=True)
    assert apply.warnings_for(https) and not apply.warnings_for(http)


def test_a_url_with_credentials_is_refused():
    with pytest.raises(apply.ApplyError):
        apply.check_url("https://user:pw@dial.example.com")
    with pytest.raises(apply.ApplyError):
        apply.check_url("ftp://dial.example.com")


# --- config ------------------------------------------------------------------


def parse(config, *argv):
    return resolve.apply_settings(config, resolve.build_parser().parse_args(argv))


def test_apply_is_off_by_default():
    assert parse({}) is None
    assert parse({"apply": {"url": "http://x"}}) is None


def test_the_flag_turns_it_on(monkeypatch):
    monkeypatch.setenv("CORE_KEY", KEY)
    config = {"apply": {"url": "http://core:8080", "apiKey": "@{env.CORE_KEY}"}}
    on = parse(config, "--apply")
    assert (on.url, on.api_key, on.timeout, on.insecure) == (
        "http://core:8080",
        KEY,
        30,
        False,
    )
    assert not on.dry_run
    assert parse(config, "--apply", "--dry-run").dry_run


def test_the_config_turns_it_on(monkeypatch):
    monkeypatch.setenv("CORE_KEY", KEY)
    config = {
        "apply": {
            "enabled": True,
            "url": "https://core.example.com",
            "apiKey": "@{env.CORE_KEY}",
            "timeout": 5,
            "insecure": True,
        }
    }
    on = parse(config)
    assert (on.timeout, on.insecure) == (5, True)


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ({"retries": 3}, "apply.retries: unknown key"),
        ({"enabled": "yes"}, "apply.enabled must be true or false"),
        ({"url": "http://x"}, "neither apply.apiKey nor apply.bearerToken"),
        ({"apiKey": "@{env.CORE_KEY}"}, "apply.url is not set"),
        ({"url": "http://x", "apiKey": "literal-key"}, "never the key itself"),
        (
            {"url": "http://x", "apiKey": "prefix-@{env.CORE_KEY}"},
            "never the key itself",
        ),
        (
            {"url": "http://x", "apiKey": "@{env.CORE_KEY}", "timeout": 0},
            "apply.timeout",
        ),
        (
            {"url": "http://x", "apiKey": "@{env.CORE_KEY}", "timeout": True},
            "apply.timeout",
        ),
        (
            {"url": "http://x", "apiKey": "@{env.CORE_KEY}", "insecure": "no"},
            "apply.insecure",
        ),
        ({"url": "dial.example.com", "apiKey": "@{env.CORE_KEY}"}, "http://"),
    ],
)
def test_bad_apply_settings(monkeypatch, block, message):
    monkeypatch.setenv("CORE_KEY", KEY)
    with pytest.raises(resolve.ResolveError, match=message):
        parse({"apply": {"enabled": True, **block}})


def test_an_unset_key_variable_is_an_error(monkeypatch):
    monkeypatch.delenv("CORE_KEY", raising=False)
    config = {"apply": {"url": "http://x", "apiKey": "@{env.CORE_KEY}"}}
    with pytest.raises(resolve.ResolveError, match="CORE_KEY"):
        parse(config, "--apply")


def test_a_bearer_token_reference_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("CORE_TOKEN", TOKEN)
    config = {"apply": {"url": "http://x", "bearerToken": "@{env.CORE_TOKEN}"}}
    on = parse(config, "--apply")
    assert (on.bearer_token, on.api_key) == (TOKEN, None)


@pytest.mark.parametrize(
    ("block", "message"),
    [
        (
            {"apiKey": "@{env.CORE_KEY}", "bearerToken": "@{env.CORE_TOKEN}"},
            "only one of",
        ),
        ({"bearerToken": "literal.jwt"}, "never the token itself"),
        ({"bearerToken": "@{env.NOPE_UNSET}"}, "NOPE_UNSET"),
        ({"bearerToken": "@{env.EMPTY_TOKEN}"}, "apply.bearerToken.*empty"),
        ({"apiKey": "@{env.EMPTY_TOKEN}"}, "apply.apiKey.*empty"),
    ],
)
def test_bad_credential_settings(monkeypatch, block, message):
    monkeypatch.setenv("CORE_KEY", KEY)
    monkeypatch.setenv("CORE_TOKEN", TOKEN)
    monkeypatch.setenv("EMPTY_TOKEN", "")
    monkeypatch.delenv("NOPE_UNSET", raising=False)
    with pytest.raises(resolve.ResolveError, match=message):
        parse({"apply": {"enabled": True, "url": "http://x", **block}})


def test_dry_run_needs_apply():
    with pytest.raises(resolve.ResolveError, match="--dry-run needs apply"):
        parse({}, "--dry-run")


def test_validate_and_apply_are_exclusive(monkeypatch):
    monkeypatch.setenv("CORE_KEY", KEY)
    config = {"apply": {"url": "http://x", "apiKey": "@{env.CORE_KEY}"}}
    with pytest.raises(resolve.ResolveError, match="cannot be combined"):
        parse(config, "--apply", "--validate")


# --- end to end --------------------------------------------------------------


def with_apply(core):
    def mutate(consumer):
        config = consumer / "config.yaml"
        config.write_text(
            config.read_text()
            + f'apply:\n  url: "{core.url}"\n  apiKey: "@{{env.CORE_KEY}}"\n'
        )

    return mutate


def test_a_run_writes_files_and_pushes(core, tmp_path):
    result, out = run_resolver(
        tmp_path, "--apply", env={"CORE_KEY": KEY}, mutate=with_apply(core)
    )
    assert result.returncode == 0, result.stderr
    assert "testing and test environments" in result.stderr
    assert (out / "model.alpha.chat.json").is_file()
    assert "Applied 6 resources" in result.stdout

    puts = core.paths()
    assert all(method == "PUT" for method, _ in puts)
    roles = [i for i, (_, path) in enumerate(puts) if "/roles/" in path]
    models = [i for i, (_, path) in enumerate(puts) if "/models/" in path]
    assert roles and models and max(roles) < min(models)
    sent = {path: body for _, path, _, body in core.requests}
    written = json.loads((out / "model.alpha.chat.json").read_text())
    assert sent["/v1/models/platform/alpha.chat"] == written
    assert KEY not in result.stdout + result.stderr


def test_the_body_is_json_whatever_the_format(core, tmp_path):
    result, out = run_resolver(
        tmp_path,
        "--apply",
        "-f",
        "yaml",
        env={"CORE_KEY": KEY},
        mutate=with_apply(core),
    )
    assert result.returncode == 0, result.stderr
    assert (out / "model.alpha.chat.yaml").is_file()
    body = {path: body for _, path, _, body in core.requests}
    assert body["/v1/models/platform/alpha.chat"]["type"]


def test_the_body_is_not_terraform_converted(core, tmp_path):
    def mutate(consumer):
        with_apply(core)(consumer)
        (consumer / "core-resources").rename(consumer / "unused")

    result, _ = run_resolver(
        tmp_path, "--apply", "-f", "tf", env={"CORE_KEY": KEY}, mutate=mutate
    )
    assert result.returncode == 0, result.stderr
    models = [body for _, path, _, body in core.requests if "/models/" in path]
    assert models and all("userRoles" in str(m) or "type" in m for m in models)
    assert not any("extra_data" in json.dumps(m) for m in models)


def test_dry_run_sends_nothing_but_still_writes_files(core, tmp_path):
    result, out = run_resolver(
        tmp_path,
        "--apply",
        "--dry-run",
        env={"CORE_KEY": KEY},
        mutate=with_apply(core),
    )
    assert result.returncode == 0, result.stderr
    assert "Plan for" in result.stdout and "PUT " in result.stdout
    assert core.requests == []
    assert (out / "model.alpha.chat.json").is_file()


def test_a_failed_push_exits_non_zero_after_the_summary(core, tmp_path):
    core.script[("PUT", "/v1/roles/platform/user")] = [(400, {"error": "bad"})]
    result, out = run_resolver(
        tmp_path, "--apply", env={"CORE_KEY": KEY}, mutate=with_apply(core)
    )
    assert result.returncode == 1
    assert "Role 'user': HTTP 400: bad" in result.stdout
    assert "apply did not finish" in result.stderr
    assert (out / "model.alpha.chat.json").is_file()


def test_apply_is_not_attempted_by_default(core, tmp_path):
    result, _ = run_resolver(tmp_path, mutate=with_apply(core))
    assert result.returncode == 0, result.stderr
    assert core.requests == []
    assert "testing" not in result.stderr


def test_a_bad_apply_block_fails_before_any_output(tmp_path):
    def mutate(consumer):
        config = consumer / "config.yaml"
        config.write_text(config.read_text() + "apply:\n  enabled: true\n")

    result, out = run_resolver(tmp_path, mutate=mutate)
    assert result.returncode == 1
    assert "apply.url is not set" in result.stderr
    assert not out.exists()


# --- registry ----------------------------------------------------------------


def test_every_kind_has_a_core_collection():
    assert {kind.name: kind.collection for kind in kinds.KINDS} == {
        "Model": "models",
        "Role": "roles",
        "CatalogSchema": "catalog_schemas",
        "Key": "keys",
        "Route": "routes",
        "Application": "applications",
        "ToolSet": "toolsets",
        "Interceptor": "interceptors",
        "Translator": "translators",
        "Router": "routers",
        "Package": "packages",
        "Policy": "policies",
        "PolicyAssignment": "policy_assignments",
        "GlobalSettings": "settings",
        "ApplicationTypeSchema": "schemas",
        "Alias": "aliases",
    }
