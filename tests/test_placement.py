"""`metadata.bucket` and `metadata.path`: where a resolved resource lives in Core.

Each test copies the synthetic fixture repo, changes it, and runs the CLI. The
fixture gives every model its path through the `placement` group
(`metadata: {path: "@{name}"}`) and every standalone document its own.
"""

import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from test_resources import PLACEMENT, Repo, _no_selection, fails


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def set_group_metadata(repo, metadata):
    """Replace the `placement` group's metadata block with the given YAML text."""
    body = f"metadata:\n{metadata}" if metadata else ""
    repo.write(
        repo.consumer / "groups/placement.yaml",
        "apiVersion: catalog.dialx.ai/v1alpha1\nkind: Group\nname: placement\n" + body,
    )


def attribute(text, key):
    found = re.search(rf"^\s*{key}\s*=\s*(.+)$", text, re.MULTILINE)
    return found.group(1) if found else None


def run_tf(repo):
    result = repo.run("--format", "tf")
    assert result.returncode == 0, result.stderr
    return result


# --- where the path comes from -------------------------------------------------


def test_path_from_the_document(repo):
    repo.document(
        repo.consumer / "resources/alpha-dev.yaml",
        "Model",
        "alpha.chat",
        metadata="metadata:\n  path: models.alpha\n",
    )
    run_tf(repo)
    text = (repo.out / "model.alpha.chat.tf").read_text()
    assert attribute(text, "path") == '"models.alpha"'


def test_path_from_a_group_template(repo):
    set_group_metadata(repo, '  path: "models.@{name}"\n')
    run_tf(repo)
    text = (repo.out / "model.alpha.chat.tf").read_text()
    assert attribute(text, "path") == '"models.alpha.chat"'


def test_path_template_can_read_the_environment(repo):
    set_group_metadata(repo, '  path: "@{env.FIXTURE_ENV}.@{name}"\n')
    run_tf(repo)
    text = (repo.out / "model.beta.chat.tf").read_text()
    assert attribute(text, "path") == '"dev.beta.chat"'


def test_there_is_no_implicit_path(repo):
    set_group_metadata(repo, "")
    result = repo.run()
    fails(result, "Model", "metadata.path is required")
    assert not repo.out.exists()


def test_null_deletes_a_metadata_key_like_any_other(repo):
    repo.document(
        repo.consumer / "resources/alpha-dev.yaml",
        "Model",
        "alpha.chat",
        metadata="metadata:\n  path: null\n",
    )
    fails(repo.run(), "Model 'alpha.chat'", "metadata.path is required")


def test_metadata_must_be_a_mapping(repo):
    repo.document(
        repo.consumer / "resources/alpha-dev.yaml",
        "Model",
        "alpha.chat",
        metadata="metadata: x\n",
    )
    fails(repo.run(), "Model 'alpha.chat'", "metadata must be a mapping")


# --- buckets -------------------------------------------------------------------


def test_the_default_bucket_is_platform(repo):
    run_tf(repo)
    for name in ("model.alpha.chat.tf", "role.user.tf", "key.ci.tf", "route.health.tf"):
        assert attribute((repo.out / name).read_text(), "bucket") == '"platform"'


def test_another_bucket_on_a_platform_kind_is_an_error(repo):
    set_group_metadata(repo, '  path: "@{name}"\n  bucket: platform-dev\n')
    fails(repo.run(), "Model", "metadata.bucket", "platform-dev", "allowed: platform")


def test_a_bucket_reference_is_expanded_before_it_is_checked(repo, monkeypatch):
    set_group_metadata(repo, '  path: "@{name}"\n  bucket: "@{env.FIXTURE_ENV}"\n')
    fails(repo.run(), "'dev' is not allowed")


def test_core_only_kinds_need_a_bucket(repo):
    repo.document(
        repo.consumer / "resources/app.yaml",
        "Application",
        "app",
        metadata="metadata:\n  path: app\n",
    )
    fails(repo.run("-f", "json"), "Application 'app'", "metadata.bucket is required")


def test_core_only_kinds_take_any_bucket(repo):
    repo.document(
        repo.consumer / "resources/app.yaml",
        "Application",
        "app",
        metadata="metadata:\n  bucket: team-apps\n  path: app\n",
    )
    result = repo.run("-f", "json")
    assert result.returncode == 0, result.stderr


# --- values --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ('"/x"', "start or end"),
        ('"x/"', "start or end"),
        ('"a//b"', "empty segment"),
        ('"a/../b"', "'.' or '..'"),
        ('"   "', "non-empty"),
        ('"openai/@{name}"', "single Core name"),
        ('"a b"', "single Core name"),
    ],
)
def test_an_invalid_path_names_the_document_and_the_reason(repo, path, reason):
    set_group_metadata(repo, f"  path: {path}\n")
    fails(repo.run(), "Model", "metadata.path", reason)
    assert not repo.out.exists()


@pytest.mark.parametrize("mode", ["off", "warn"])
def test_placement_errors_ignore_the_validate_setting(repo, mode):
    set_group_metadata(repo, "")
    repo.config(append=f"\nvalidate: {mode}\n")
    fails(repo.run(), "metadata.path is required")
    assert not repo.out.exists()


def test_validate_only_runs_the_placement_checks_too(repo):
    set_group_metadata(repo, "")
    fails(repo.run("--validate"), "metadata.path is required")


# --- collisions ----------------------------------------------------------------


def test_two_models_with_one_path_collide(repo):
    set_group_metadata(repo, "  path: models\n")
    result = repo.run()
    fails(result, "platform/models", "give them different metadata.path")
    assert "Model 'alpha.chat'" in result.stderr or "Model 'beta.chat'" in result.stderr
    assert not repo.out.exists()


def test_the_same_path_in_two_kinds_is_fine(repo):
    repo.document(
        repo.consumer / "resources/team/user-key.yaml",
        "Key",
        "user-key",
        "spec:\n  key: k\n  project: p\n  roles: [user]\n",
        metadata="metadata:\n  path: user\n",
    )
    result = repo.run("-f", "json")
    assert result.returncode == 0, result.stderr
    assert (repo.out / "role.user.json").is_file()
    assert (repo.out / "key.user-key.json").is_file()


# --- output --------------------------------------------------------------------


def test_json_and_yaml_stay_the_bare_spec(repo):
    assert repo.run().returncode == 0
    assert "metadata" not in repo.read("model.alpha.chat.json")
    assert repo.run("-f", "yaml").returncode == 0
    assert "metadata" not in (repo.out / "model.alpha.chat.yaml").read_text()


def test_role_name_follows_the_documents_bucket_and_path(repo):
    repo.document(
        repo.consumer / "resources/team/user-role.yaml",
        "Role",
        "user",
        "spec:\n  limits: {}\n",
        metadata="metadata:\n  path: team.user\n",
    )
    run_tf(repo)
    text = (repo.out / "role.user.tf").read_text()
    assert attribute(text, "path") == '"team.user"'
    assert attribute(text, "name") is None


# --- selection -----------------------------------------------------------------


def test_a_group_rule_can_select_on_a_previous_groups_metadata(repo):
    set_group_metadata(repo, '  path: "shared.@{name}"\n')
    repo.write(
        repo.consumer / "groups/shared.yaml",
        "apiVersion: catalog.dialx.ai/v1alpha1\nkind: Group\nname: shared\n"
        "spec:\n  maxRetryAttempts: 7\n",
    )
    repo.config(
        {
            "      - name: placement\n": "      - name: placement\n"
            "      - name: shared\n"
            "        select: '.metadata.path == \"shared.*\"'\n"
        }
    )
    assert repo.run().returncode == 0
    assert repo.read("model.beta.chat.json")["maxRetryAttempts"] == 7


def test_exclude_sees_the_metadata_a_catalog_document_carries(repo):
    path = repo.catalog / "models/dial.alpha.chat.yaml"
    path.write_text(path.read_text() + "metadata:\n  path: catalog-path\n")
    _no_selection(
        repo,
        "  models:\n    exclude:\n"
        "      select: '.metadata.path == \"catalog-path\"'\n" + PLACEMENT,
    )
    assert repo.run().returncode == 0
    assert "model.dial.alpha.chat.json" not in repo.names()
    assert len(repo.names("model.*")) == 3


def test_exclude_does_not_see_the_metadata_a_group_adds_later(repo):
    _no_selection(
        repo,
        "  models:\n    exclude:\n"
        "      select: '.metadata.path == \"beta.chat\"'\n" + PLACEMENT,
    )
    assert repo.run().returncode == 0
    assert "model.beta.chat.json" in repo.names()
