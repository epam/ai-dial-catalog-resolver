"""Policy, PolicyAssignment and GlobalSettings (Core 0.51.0, provider 0.3.10)."""

import pytest
from test_apply import core, names, no_sleep, resource, settings  # noqa: F401
from test_resources import Repo, fails

from ai_dial_catalog_resolver import apply, kinds, terraform


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def placed(path):
    return {"bucket": "platform", "path": path}


# --- the path rule -------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "path", "ok"),
    [
        (kinds.POLICY, "team-budget", True),
        (kinds.POLICY, "ORG/team-budget", True),
        (kinds.POLICY, "a/b/c", False),
        (kinds.POLICY, "a b", False),
        (kinds.POLICY_ASSIGNMENT, "ORG/a1", True),
        (kinds.POLICY_ASSIGNMENT, "a1", False),
        (kinds.POLICY_ASSIGNMENT, "a/b/c", False),
        (kinds.GLOBAL_SETTINGS, "global", True),
        (kinds.GLOBAL_SETTINGS, "other", False),
        (kinds.ROUTER, "a/b", False),
        (kinds.MODEL, "a/b", False),
    ],
)
def test_path_rule_per_kind(kind, path, ok):
    if ok:
        kinds.check_placement(kind, placed(path), "doc")
    else:
        with pytest.raises(kinds.KindError, match="metadata.path"):
            kinds.check_placement(kind, placed(path), "doc")


def test_the_message_names_the_expected_shape():
    with pytest.raises(kinds.KindError, match="<folder>/<name>"):
        kinds.check_placement(kinds.POLICY_ASSIGNMENT, placed("only-id"), "doc")


def test_a_fixed_path_is_filled_in():
    assert kinds.apply_fixed_path(kinds.GLOBAL_SETTINGS, {"bucket": "platform"}) == {
        "bucket": "platform",
        "path": "global",
    }
    given = {"path": "mine"}
    assert kinds.apply_fixed_path(kinds.GLOBAL_SETTINGS, given) is given
    assert kinds.apply_fixed_path(kinds.POLICY, {}) == {}


def test_every_new_kind_is_platform_only():
    for kind in (kinds.POLICY, kinds.POLICY_ASSIGNMENT, kinds.GLOBAL_SETTINGS):
        assert kind.buckets == ("platform",)
        assert not kind.include_by_default


# --- lint ------------------------------------------------------------------------

BUDGET = {
    "kind": "budget",
    "quantity": "cost",
    "per": [],
    "object": ["*"],
    "cost": {"day": 1},
    "priority": 1,
}


@pytest.mark.parametrize(
    ("spec", "messages"),
    [
        (BUDGET, 0),
        ({**BUDGET, "priority": None}, 1),
        ({**BUDGET, "kind": "cap"}, 1),
        ({**BUDGET, "kind": "cap", "priority": None}, 0),
        ({**BUDGET, "quantity": "tokens"}, 1),
        ({**BUDGET, "subject": []}, 1),
        ({**BUDGET, "id": "x", "costObject": "ORG"}, 2),
    ],
)
def test_policy_lint(spec, messages):
    assert len(kinds.POLICY.lint({"spec": spec}, "Policy 'p'")) == messages


def test_assignment_lint_flags_a_derived_id():
    found = kinds.POLICY_ASSIGNMENT.lint(
        {"spec": {"policy": "p", "id": "x"}}, "PolicyAssignment 'a'"
    )
    assert len(found) == 1 and "id" in found[0]


def test_an_assignment_carries_its_cost_object_from_the_path():
    derive = kinds.POLICY_ASSIGNMENT.derive
    assert derive({"policy": "p"}, placed("ORG/a")) == {
        "policy": "p",
        "costObject": "ORG",
    }
    given = {"policy": "p", "costObject": "OTHER"}
    assert derive(given, placed("ORG/a")) is given


# --- terraform -----------------------------------------------------------------


def test_global_settings_has_no_path_in_terraform():
    attributes = terraform.build_attributes(
        {"retriableErrorCodes": [429]},
        "settings",
        placed("global"),
        kind=kinds.GLOBAL_SETTINGS,
    )
    assert attributes["bucket"] == "platform"
    assert "path" not in attributes
    assert attributes["retriable_error_codes"] == [429]


def test_derived_fields_are_not_written():
    attributes = terraform.build_attributes(
        {"policy": "p", "id": "x", "costObject": "ORG"},
        "a",
        placed("ORG/a"),
        kind=kinds.POLICY_ASSIGNMENT,
    )
    assert "id" not in attributes and "cost_object" not in attributes
    assert attributes["path"] == "ORG/a"


def document(repo, kind, name, body, path):
    return repo.document(
        repo.consumer / f"resources/{name}.yaml",
        kind,
        name,
        body,
        metadata=f"metadata:\n  path: {path}\n" if path else False,
    )


def test_global_settings_needs_no_path(repo):
    document(
        repo,
        "GlobalSettings",
        "settings",
        "spec:\n  retriableErrorCodes: [429]\n",
        None,
    )
    result = repo.run("--format", "tf.json")
    assert result.returncode == 0, result.stderr
    body = repo.read("globalsettings.settings.tf.json")["resource"][
        "aidial_global_settings"
    ]["settings"]
    assert body == {"bucket": "platform", "retriable_error_codes": [429]}


def test_two_settings_documents_collide(repo):
    document(repo, "GlobalSettings", "one", "spec: {}\n", None)
    document(repo, "GlobalSettings", "two", "spec: {}\n", None)
    fails(repo.run(), "both resolve to platform/global")


def test_a_policy_links_a_package_and_an_assignment_links_the_policy(repo):
    document(repo, "Package", "team", "spec:\n  deployments: [m]\n", "team")
    document(
        repo,
        "Policy",
        "budget",
        "spec:\n  kind: budget\n  quantity: cost\n  per: []\n  priority: 1\n"
        "  object: ['@team', '*']\n  cost:\n    day: 1\n",
        "ORG/budget",
    )
    document(
        repo,
        "PolicyAssignment",
        "everyone",
        "spec:\n  policy: ORG/budget\n  subject:\n"
        "    - {function: TRUE, source: x, targets: []}\n",
        "ORG/everyone",
    )
    result = repo.run("--format", "tf")
    assert result.returncode == 0, result.stderr
    policy = (repo.out / "policy.budget.tf").read_text()
    assert "aidial_package.team.reference" in policy and '"*"' in policy
    assignment = (repo.out / "policyassignment.everyone.tf").read_text()
    assert "aidial_policy.budget.path" in assignment


# --- apply ---------------------------------------------------------------------


def test_apply_order_follows_package_policy_assignment():
    items = [
        resource(kinds.POLICY_ASSIGNMENT, "a", {"policy": "ORG/p"}, path="ORG/a"),
        resource(kinds.POLICY, "p", {"object": ["@team"]}, path="ORG/p"),
        resource(kinds.PACKAGE, "team", {"deployments": ["m"]}),
    ]
    assert names(apply.order(items)) == [
        ("Package", "team"),
        ("Policy", "p"),
        ("PolicyAssignment", "a"),
    ]


def test_locations_keep_the_folder():
    item = resource(kinds.POLICY_ASSIGNMENT, "a", path="ORG/a")
    assert item.location == "policy_assignments/platform/ORG/a"
    assert resource(kinds.GLOBAL_SETTINGS, "s", path="global").location == (
        "settings/platform/global"
    )


def test_settings_are_a_settings_manifest_in_the_batch(core):  # noqa: F811
    core.script[("PUT", "/v1/settings/platform/global")] = [(404, "not found")]
    batch = ("POST", "/v1/admin/apply")
    core.script[batch] = [
        (
            200,
            {
                "applied": 1,
                "failed": 0,
                "results": [
                    {"entityId": "settings/platform/global", "status": "APPLIED"}
                ],
            },
        )
    ]
    plan = apply.order([resource(kinds.GLOBAL_SETTINGS, "s", {}, path="global")])
    result = apply.push(plan, settings(core), sleep=no_sleep)
    assert result.ok
    manifest = core.requests[1][3]["manifests"][0]
    assert (manifest["kind"], manifest["name"]) == (
        "Settings",
        "settings/platform/global",
    )
