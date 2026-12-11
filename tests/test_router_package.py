"""The Router and Package kinds (Core 0.51.0, provider 0.3.10)."""

import pytest
from test_resources import Repo, fails

from ai_dial_catalog_resolver import kinds, terraform


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def run(repo, fmt):
    result = repo.run("--format", fmt)
    assert result.returncode == 0, result.stderr
    return result


def add_router(repo, body="spec:\n  mode: proxy\n", metadata=True):
    return repo.document(
        repo.consumer / "resources/fast-router.yaml",
        "Router",
        "fast",
        body,
        metadata=metadata,
    )


def add_package(repo, body="spec:\n  deployments: [alpha.chat]\n", metadata=True):
    return repo.document(
        repo.consumer / "resources/team.yaml",
        "Package",
        "team",
        body,
        metadata=metadata,
    )


# --- registry ----------------------------------------------------------------


def test_registry_entries():
    assert kinds.by_section("routers") is kinds.ROUTER
    assert kinds.by_section("packages") is kinds.PACKAGE
    assert kinds.ROUTER.terraform_resource == "aidial_router"
    assert kinds.PACKAGE.terraform_resource == "aidial_package"
    assert kinds.ROUTER.collection == "routers"
    assert kinds.PACKAGE.collection == "packages"
    assert kinds.ROUTER.buckets == kinds.PACKAGE.buckets == ("platform",)
    assert not kinds.ROUTER.include_by_default
    assert not kinds.PACKAGE.include_by_default


# --- lint --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec", "messages"),
    [
        ({"mode": "proxy"}, 0),
        ({"mode": "decision", "decision": {"body": "{}"}}, 0),
        ({"decision": {"body": "{}"}}, 1),
        ({"mode": "proxy", "decision": {"body": "{}"}}, 1),
        ({"endpoint": "http://x"}, 1),
        ("not a mapping", 0),
    ],
)
def test_router_lint(spec, messages):
    assert len(kinds.ROUTER.lint({"spec": spec}, "Router 'r'")) == messages


@pytest.mark.parametrize(
    ("spec", "messages"),
    [
        ({"deployments": ["a"]}, 0),
        ({"deployments": []}, 1),
        ({"description": "x"}, 0),
    ],
)
def test_package_lint(spec, messages):
    assert len(kinds.PACKAGE.lint({"spec": spec}, "Package 'p'")) == messages


# --- placement ---------------------------------------------------------------


def test_default_bucket_is_platform(repo):
    add_router(repo)
    add_package(repo)
    run(repo, "json")
    assert (repo.out / "router.fast.json").is_file()
    assert (repo.out / "package.team.json").is_file()


def test_other_bucket_is_fatal(repo):
    add_package(repo, metadata="metadata:\n  bucket: public\n  path: team\n")
    fails(repo.run(), "platform")


@pytest.mark.parametrize("kind_path", ["a/b", "a b"])
def test_router_path_is_one_core_name(repo, kind_path):
    add_router(repo, metadata=f"metadata:\n  path: {kind_path!r}\n")
    fails(repo.run(), "metadata.path")


# --- terraform ---------------------------------------------------------------


def test_router_resource_in_hcl(repo):
    add_router(
        repo,
        "spec:\n  mode: decision\n  decision:\n    maxDecisions: 3\n"
        "  interfaces:\n    openaiChatCompletions:\n      baseUrl: http://r\n",
    )
    run(repo, "tf")
    text = (repo.out / "router.fast.tf").read_text()
    assert 'resource "aidial_router" "fast"' in text
    assert 'bucket = "platform"' in text
    assert "max_decisions = 3" in text
    assert "openaiChatCompletions" in text
    assert "base_url" in text


def test_package_resource_keeps_the_deployment_order(repo):
    add_package(repo, "spec:\n  deployments: [b, a]\n")
    run(repo, "tf.json")
    body = repo.read("package.team.tf.json")["resource"]["aidial_package"]["team"]
    assert body["deployments"] == ["b", "a"]
    assert body["path"] == "team"


# --- links -------------------------------------------------------------------


def alias(repo, target):
    repo.document(
        repo.consumer / "resources/via.yaml",
        "Alias",
        "via",
        f"spec:\n  presentAs: router\n  target:\n    path: {target}\n",
    )


def test_alias_links_to_a_router(repo):
    add_router(repo)
    alias(repo, "routers/fast")
    run(repo, "tf")
    text = (repo.out / "alias.via.tf").read_text()
    assert 'target_path = "routers/${aidial_router.fast.api_name}"' in text


def test_alias_to_a_router_outside_the_run_stays_literal(repo):
    alias(repo, "routers/elsewhere")
    run(repo, "tf")
    assert (
        'target_path = "routers/elsewhere"' in (repo.out / "alias.via.tf").read_text()
    )


def test_a_package_is_a_link_target_through_its_reference():
    index = terraform.build_link_index(
        [
            kinds.Resolved(
                kinds.PACKAGE,
                "team",
                {"bucket": "platform", "path": "team"},
                {"deployments": ["a"]},
            )
        ]
    )
    target = index["Package"]["@team"]
    assert target.expression == "aidial_package.team.reference"
