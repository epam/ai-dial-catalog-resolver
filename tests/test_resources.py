"""Documents, selection, layering and output across the resource kinds.

Each test copies the synthetic fixture repo, changes it, and runs the CLI. The
scenarios follow the specs of the resource-kind-registry change.
"""

import json
import pathlib
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))


ROOT = pathlib.Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests/fixtures"
ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "FIXTURE_KEY": "k",
    "FIXTURE_ENV": "dev",
}

CORE_ONLY = {
    "Application",
    "ToolSet",
    "Interceptor",
    "Translator",
}
API = "catalog.dialx.ai/v1alpha1"
LEGACY = "models.dialx.ai/v1alpha1"


class Repo:
    """A copy of the fixture repo that tests can edit and run."""

    def __init__(self, tmp_path):
        shutil.copytree(FIXTURES, tmp_path / "fix")
        self.catalog = tmp_path / "fix/catalog"
        self.consumer = tmp_path / "fix/consumer"
        self.out = self.consumer / "resolved/dev"

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def document(self, path, kind, name, body="", api=API, labels="", metadata=True):
        """Write a document; `metadata=True` places it at `path: <name>`.

        A kind without a Terraform resource also needs a bucket, so it gets
        `bucket: tests`. Pass `metadata=False` to write none, or a string to
        write that text as the `metadata:` block.
        """
        if metadata is True:
            bucket = "  bucket: tests\n" if kind in CORE_ONLY else ""
            metadata = f"metadata:\n{bucket}  path: {name}\n"
        elif not metadata:
            metadata = ""
        text = (
            f"apiVersion: {api}\nkind: {kind}\nname: {name}\n{labels}{metadata}{body}"
        )
        return self.write(path, text)

    def config(self, replace=None, append=""):
        path = self.consumer / "config.yaml"
        text = path.read_text()
        for old, new in (replace or {}).items():
            assert old in text, old
            text = text.replace(old, new)
        path.write_text(text + append)

    def run(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "resolve.py"), *args],
            cwd=self.consumer,
            capture_output=True,
            text=True,
            check=False,
            env=ENV,
        )

    def names(self, pattern="*"):
        return sorted(p.name for p in self.out.glob(pattern))

    def read(self, name):
        return json.loads((self.out / name).read_text())


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def fails(result, *expected):
    assert result.returncode == 1, result.stdout + result.stderr
    for text in expected:
        assert text in result.stderr, result.stderr


# --- document envelope ------------------------------------------------------


def test_complete_envelope_is_read_as_that_kind_and_name(repo):
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert "model.alpha.chat.json" in repo.names()


def test_missing_name_names_the_file(repo):
    path = repo.catalog / "models/beta.chat.yaml"
    path.write_text(path.read_text().replace("name: beta.chat\n", ""))
    fails(repo.run(), str(path), "has no name")


def test_unknown_top_level_field_names_file_and_field(repo):
    path = repo.catalog / "models/beta.chat.yaml"
    path.write_text(path.read_text() + "placement: {}\n")
    fails(repo.run(), str(path), ".placement")


def test_name_may_not_contain_a_path_separator(repo):
    repo.document(repo.consumer / "resources/bad.yaml", "Model", "a/b")
    fails(repo.run(), "path separator")


def test_invalid_yaml_names_the_file(repo):
    path = repo.write(repo.consumer / "resources/broken.yaml", "a: [1, 2\n")
    fails(repo.run(), str(path), "not valid YAML")


# --- accepted API versions --------------------------------------------------


def test_canonical_version_writes_no_apiversion_warning(repo):
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert "deprecated" not in result.stderr


@pytest.mark.parametrize("kind", ["Model", "Role", "Key"])
def test_earlier_version_is_an_error_on_every_kind(repo, kind):
    path = repo.document(
        repo.consumer / "resources/earlier.yaml", kind, "x", api=LEGACY
    )
    fails(repo.run(), str(path), "apiVersion must be", API, LEGACY)


def test_unknown_version_names_the_accepted_value(repo):
    repo.document(repo.consumer / "resources/v2.yaml", "Model", "x", api="v2")
    fails(repo.run(), "v2", API)


# --- known kinds ------------------------------------------------------------


def test_unknown_kind_names_file_kind_and_supported_kinds(repo):
    path = repo.document(repo.consumer / "resources/typo.yaml", "Modle", "x")
    fails(repo.run(), str(path), "Modle", "Model, Role")


def test_group_in_a_resource_directory_is_rejected(repo):
    repo.document(repo.consumer / "resources/g.yaml", "Group", "g")
    fails(repo.run(), "groups belong in groupsPath")


# --- scanning ---------------------------------------------------------------


def test_catalog_kind_comes_from_the_field_not_the_folder(repo):
    repo.document(
        repo.catalog / "models/extra.yaml", "Role", "extra", "spec:\n  limits: {}\n"
    )
    repo.document(
        repo.catalog / "roles/other.yaml", "Role", "other", "spec:\n  limits: {}\n"
    )
    repo.config(append="  roles:\n    include:\n      select: '.name == \"*\"'\n")
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert {"role.extra.json", "role.other.json"} <= set(repo.names())


def test_hidden_files_and_directories_are_skipped(repo):
    repo.write(repo.catalog / ".hidden-ci.yml", "stages: [build]\n")
    repo.write(repo.catalog / ".github/workflow.yaml", "on: push\n")
    result = repo.run()
    assert result.returncode == 0, result.stderr


def test_non_resource_yaml_in_the_catalog_fails_naming_the_file(repo):
    path = repo.write(repo.catalog / "ci.yml", "stages: [build]\n")
    fails(repo.run(), str(path), "not a resource document")


def test_duplicate_in_the_catalog_names_both_files(repo):
    copy = repo.catalog / "models/copy.yaml"
    shutil.copy(repo.catalog / "models/beta.chat.yaml", copy)
    fails(repo.run(), "duplicate Model 'beta.chat'", "beta.chat.yaml", "copy.yaml")


def test_duplicate_in_one_resource_directory_names_both_files(repo):
    shutil.copy(
        repo.consumer / "resources/alpha-dev.yaml",
        repo.consumer / "resources/again.yaml",
    )
    fails(repo.run(), "duplicate Model 'alpha.chat'", "again.yaml")


def test_same_name_in_different_kinds_resolves_both(repo):
    repo.document(
        repo.consumer / "resources/m.yaml", "Model", "admin", "spec:\n  type: chat\n"
    )
    repo.document(
        repo.consumer / "resources/r.yaml", "Role", "admin", "spec:\n  limits: {}\n"
    )
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert {"model.admin.json", "role.admin.json"} <= set(repo.names())


def test_resource_files_may_have_any_name_in_any_subdirectory(repo):
    repo.document(
        repo.consumer / "resources/deep/er/x.yml",
        "Role",
        "deep",
        "spec:\n  limits: {}\n",
    )
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert "role.deep.json" in repo.names()


def test_missing_resources_directory_names_the_absolute_path(repo):
    shutil.rmtree(repo.consumer / "resources")
    fails(repo.run(), f"{repo.consumer}/resources")


def test_catalog_path_narrows_the_scan(repo):
    repo.write(repo.catalog / "other/junk.yaml", "x: 1\n")
    fails(repo.run(), "junk.yaml")
    repo.config({"location: ../catalog\n": "location: ../catalog\n  path: models/\n"})
    assert repo.run().returncode == 0


# --- removed settings -------------------------------------------------------


@pytest.mark.parametrize(
    "append,expected",
    [
        ("\ninclude:\n  names: [a]\n", ["'include' moved", "resources.models.include"]),
        ("\nexclude:\n  names: [a]\n", ["resources.models.exclude"]),
        ("\ngroups: []\n", ["resources.models.groups"]),
        ("\nenv:\n  path: envs/dev/\n", ["env.path", "resourcesPath"]),
        (
            "\nterraform:\n  resourceType: aidial_model\n",
            [
                "terraform.resourceType",
                "was removed",
                "terraform.schema",
                "terraform.linkReferences",
            ],
        ),
        (
            "\nterraform:\n  bucket: b\n",
            ["terraform.bucket", "metadata.bucket"],
        ),
        ("\nterraform:\n  path: p\n", ["terraform.path", "metadata.path"]),
        ("\nterraform:\n  name: n\n", ["terraform.name"]),
        ("\nroles:\n  schema: s.json\n", ["roles.schema", "never read"]),
    ],
)
def test_removed_settings_name_their_replacement(repo, append, expected):
    repo.config(append=append)
    result = repo.run()
    fails(result, *expected)
    assert not repo.out.exists()


@pytest.mark.parametrize(
    ("section", "key"),
    [("roles", "path"), ("catalogSchemas", "bucket"), ("applications", "bucket")],
)
def test_placement_settings_of_a_section_are_removed(repo, section, key):
    repo.config(append=f"  {section}:\n    terraform:\n      {key}: x\n")
    fails(
        repo.run(),
        f"resources.{section}.terraform.{key}",
        f"metadata.{key}",
    )
    assert not repo.out.exists()


def test_link_references_must_be_a_boolean(repo):
    repo.config(append='\nterraform:\n  linkReferences: "yes"\n')
    result = repo.run()
    fails(result, "terraform.linkReferences", "true or false")
    assert not repo.out.exists()


def test_catalog_schema_is_rejected(repo):
    repo.config({"location: ../catalog\n": "location: ../catalog\n  schema: s.json\n"})
    fails(repo.run(), "catalog.schema", "never read")


# --- selection --------------------------------------------------------------


def test_unknown_section_and_key_are_named(repo):
    repo.config(append="  modles: {}\n")
    fails(repo.run(), "resources.modles", "models, roles")


def test_unknown_key_in_a_section_is_named(repo):
    repo.config({"    include:\n": "    filter: x\n    include:\n"})
    fails(repo.run(), "resources.models.filter")


def test_names_or_select(repo):
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert repo.names("model.*") == [
        "model.alpha.chat.json",
        "model.beta.chat.json",
        "model.dial.alpha.chat.json",
    ]


def test_exclude_wins_over_include(repo):
    repo.config(
        {
            "names:\n        - dial.alpha.chat\n": "names:\n        - dial.alpha.chat\n        - gamma.chat-reasoning\n"
        }
    )
    assert repo.run().returncode == 0
    assert "model.gamma.chat-reasoning.json" not in repo.names()


def _no_selection(repo, section="  models: {}\n"):
    text = (repo.consumer / "config.yaml").read_text()
    repo.write(
        repo.consumer / "config.yaml",
        text[: text.index("resources:")] + "resources:\n" + section,
    )


PLACEMENT = "    groups:\n      - name: placement\n"


def test_every_catalog_model_is_selected_without_include_or_exclude(repo):
    _no_selection(repo, "  models:\n" + PLACEMENT)
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert len(repo.names("model.*")) == 4


def test_exclude_only_keeps_the_rest(repo):
    _no_selection(
        repo,
        "  models:\n    exclude:\n      select: '.name == \"*-reasoning\"'\n"
        + PLACEMENT,
    )
    assert repo.run().returncode == 0
    assert len(repo.names("model.*")) == 3


def _catalog_role(repo, name="cr"):
    repo.document(
        repo.catalog / f"roles/{name}.yaml", "Role", name, "spec:\n  limits: {}\n"
    )


def test_catalog_roles_are_not_resolved_without_a_roles_section(repo):
    _catalog_role(repo)
    assert repo.run().returncode == 0
    assert "role.cr.json" not in repo.names()


def test_empty_include_of_another_kind_is_an_error(repo):
    _catalog_role(repo)
    repo.config(append="  roles:\n    include: {}\n")
    fails(repo.run(), "resources.roles.include", '.name == "*"')


def test_all_of_a_kind_with_a_star_selector(repo):
    _catalog_role(repo)
    _catalog_role(repo, "cs")
    repo.config(append="  roles:\n    include:\n      select: '.name == \"*\"'\n")
    assert repo.run().returncode == 0
    assert {"role.cr.json", "role.cs.json", "role.user.json"} <= set(repo.names())


def test_include_that_matches_nothing_names_the_section(repo):
    repo.config(
        {"names:\n        - dial.alpha.chat\n": "names:\n        - dial.alpha.chat\n"}
    )
    _no_selection(repo, "  models:\n    include:\n      names: [does-not-exist]\n")
    fails(repo.run(), "resources.models.include")


def test_unsupported_selector_is_an_error(repo):
    _no_selection(repo, "  models:\n    include:\n      select: '(.a == \"1\")'\n")
    fails(repo.run(), "unsupported selector")


def test_selection_does_not_apply_to_standalone_documents(repo):
    _no_selection(
        repo,
        "  models:\n    include:\n      names: [beta.chat, alpha.chat]\n" + PLACEMENT,
    )
    assert repo.run().returncode == 0
    assert "role.user.json" in repo.names()
    assert repo.names("model.*") == ["model.alpha.chat.json", "model.beta.chat.json"]


# --- layering ---------------------------------------------------------------


def test_override_is_merged_over_the_catalog_document(repo):
    assert repo.run().returncode == 0
    assert repo.read("model.alpha.chat.json")["displayName"] == "Alpha (dev)"


def test_override_of_an_unselected_document_is_an_error(repo):
    path = repo.document(
        repo.consumer / "resources/gamma.yaml", "Model", "gamma.chat-reasoning"
    )
    fails(repo.run(), str(path), "gamma.chat-reasoning", "not selected")


def test_private_model_is_standalone_and_gets_groups(repo):
    repo.document(
        repo.consumer / "resources/private.yaml",
        "Model",
        "team.private",
        "spec:\n  type: chat\n  overrideName: priv\n",
        labels="labels:\n  provider: acme\n",
    )
    assert repo.run().returncode == 0
    private = repo.read("model.team.private.json")
    assert private["upstreams"][0]["weight"] == 1, "group applied to a standalone"


def test_override_beats_group(repo):
    path = repo.consumer / "resources/alpha-dev.yaml"
    path.write_text(path.read_text() + "  upstreams:\n    - endpoint: https://mine\n")
    assert repo.run().returncode == 0
    assert repo.read("model.alpha.chat.json")["upstreams"] == [
        {"endpoint": "https://mine"}
    ]


def test_earlier_group_enables_a_later_one(repo):
    repo.document(
        repo.consumer / "groups/tier.yaml",
        "Group",
        "tier",
        labels="labels:\n  tier: gold\n",
    )
    repo.document(
        repo.consumer / "groups/gold.yaml",
        "Group",
        "gold",
        "spec:\n  displayVersion: gold\n",
    )
    repo.config(
        {
            "    groups:\n": "    groups:\n"
            "      - name: tier\n        select: '.labels.provider == \"acme\"'\n"
            "      - name: gold\n        select: '.labels.tier == \"gold\"'\n"
        }
    )
    assert repo.run().returncode == 0
    assert repo.read("model.alpha.chat.json")["displayVersion"] == "gold"
    assert repo.read("model.beta.chat.json").get("displayVersion") != "gold"


def test_groups_apply_only_to_their_own_kind(repo):
    repo.document(
        repo.consumer / "groups/ceiling.yaml",
        "Group",
        "ceiling",
        "spec:\n  costLimit:\n    minute: 3\n",
    )
    repo.config(append="  roles:\n    groups:\n      - name: ceiling\n")
    assert repo.run().returncode == 0
    assert repo.read("role.user.json")["costLimit"] == {"minute": 3, "day": 50}
    assert "costLimit" not in repo.read("model.alpha.chat.json")


def test_missing_group_file_names_the_expected_path(repo):
    repo.config(append="  roles:\n    groups:\n      - name: nope\n")
    fails(repo.run(), f"{repo.consumer}/groups/nope.yaml")


def test_resources_path_layers_later_directories_over_earlier_ones(repo):
    repo.document(
        repo.consumer / "extra/user.yaml",
        "Role",
        "user",
        "spec:\n  costLimit:\n    day: 99\n",
    )
    repo.config(append="")
    path = repo.consumer / "config.yaml"
    path.write_text(
        path.read_text().replace(
            "resourcesPath: resources/\n",
            "resourcesPath:\n  - resources/\n  - extra/\n",
        )
    )
    assert repo.run().returncode == 0
    role = repo.read("role.user.json")
    assert role["costLimit"] == {"day": 99}
    assert role["limits"] == {"alpha.chat": {"minute": 1000}}


def test_standalone_first_layer_is_its_base(repo):
    repo.document(
        repo.consumer / "extra/new.yaml", "Role", "new", "spec:\n  limits: {}\n"
    )
    repo.document(
        repo.consumer / "extra2/new.yaml",
        "Role",
        "new",
        "spec:\n  costLimit:\n    day: 1\n",
    )
    path = repo.consumer / "config.yaml"
    path.write_text(
        path.read_text().replace(
            "resourcesPath: resources/\n",
            "resourcesPath:\n  - resources/\n  - extra/\n  - extra2/\n",
        )
    )
    assert repo.run().returncode == 0
    assert repo.read("role.new.json") == {"limits": {}, "costLimit": {"day": 1}}


# --- output -----------------------------------------------------------------


def test_format_comes_from_the_config(repo):
    repo.config({"output:\n": "output:\n  format: tf\n"})
    assert repo.run().returncode == 0
    assert "model.alpha.chat.tf" in repo.names()


def test_format_flag_overrides_the_config(repo):
    repo.config({"output:\n": "output:\n  format: tf\n"})
    assert repo.run("-f", "yaml").returncode == 0
    assert "model.alpha.chat.yaml" in repo.names()
    assert "model.alpha.chat.tf" not in repo.names()


def test_unknown_output_format_is_an_error(repo):
    repo.config({"output:\n": "output:\n  format: hcl\n"})
    fails(repo.run(), "hcl", "tf.json")


def test_shared_name_gets_distinct_files(repo):
    repo.document(repo.consumer / "resources/m.yaml", "Model", "admin")
    repo.document(repo.consumer / "resources/r.yaml", "Role", "admin")
    assert repo.run().returncode == 0
    assert {"model.admin.json", "role.admin.json"} <= set(repo.names())


MANIFEST = ".resolver-manifest.json"


def prune_on(repo, value="true"):
    text = (repo.consumer / "config.yaml").read_text()
    if "  prune: " in text:
        repo.config({"  prune: true\n": f"  prune: {value}\n"})
    else:
        repo.config(
            {"  path: resolved/dev/\n": f"  path: resolved/dev/\n  prune: {value}\n"}
        )


def test_default_deletes_nothing_and_writes_no_manifest(repo):
    assert repo.run().returncode == 0
    (repo.out / "model.removed.json").write_text("{}")
    assert repo.run().returncode == 0
    assert "model.removed.json" in repo.names()
    assert MANIFEST not in repo.names(".*")


def test_prune_removes_a_file_dropped_by_a_filter_change(repo):
    prune_on(repo)
    assert repo.run().returncode == 0
    assert "model.dial.alpha.chat.json" in repo.names()
    repo.config({"        - dial.alpha.chat": "        - dial.nothing"})
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert "model.dial.alpha.chat.json" not in repo.names()
    assert "role.user.json" in repo.names()
    assert "model.dial.alpha.chat.json" not in repo.read(MANIFEST)["files"]


def test_prune_format_switch_leaves_only_the_new_format(repo):
    prune_on(repo)
    assert repo.run("-f", "tf.json").returncode == 0
    assert repo.run("-f", "tf").returncode == 0
    assert not repo.names("*.tf.json")
    assert "model.alpha.chat.tf" in repo.names()


def test_first_run_after_enabling_deletes_nothing(repo):
    assert repo.run().returncode == 0
    (repo.out / "model.removed.json").write_text("{}")
    prune_on(repo)
    assert repo.run().returncode == 0
    assert "model.removed.json" in repo.names()
    assert MANIFEST in repo.names(".*")


def test_unlisted_files_are_kept(repo):
    prune_on(repo)
    repo.out.mkdir(parents=True)
    keep = ["README.md", "providers.tf", "notes.json", "model.lookalike.json"]
    for name in keep:
        (repo.out / name).write_text("x")
    (repo.out / "sub").mkdir()
    (repo.out / "sub/model.old.json").write_text("{}")
    assert repo.run().returncode == 0
    assert repo.run().returncode == 0
    assert set(keep) <= set(repo.names())
    assert (repo.out / "sub/model.old.json").exists()


def test_turning_prune_off_leaves_the_manifest_alone(repo):
    prune_on(repo)
    assert repo.run().returncode == 0
    before = (repo.out / MANIFEST).read_text()
    prune_on(repo, "false")
    assert repo.run().returncode == 0
    assert (repo.out / MANIFEST).read_text() == before


def test_manifest_is_deterministic_and_sorted(repo):
    prune_on(repo)
    assert repo.run().returncode == 0
    first = (repo.out / MANIFEST).read_text()
    assert repo.run().returncode == 0
    assert (repo.out / MANIFEST).read_text() == first
    files = repo.read(MANIFEST)["files"]
    assert files == sorted(files) and MANIFEST not in files


def test_non_boolean_prune_is_an_error(repo):
    prune_on(repo, '"yes"')
    fails(repo.run(), "output.prune", "true or false")
    assert not repo.out.exists()


@pytest.mark.parametrize("text", ["not json", "[]", '{"files": "x"}', '{"files": [1]}'])
def test_invalid_manifest_fails_before_writing(repo, text):
    prune_on(repo)
    repo.write(repo.out / MANIFEST, text)
    fails(repo.run(), "not a resolver manifest")
    assert repo.names() == [MANIFEST]


@pytest.mark.parametrize("entry", ["../providers.tf", "sub/x.json", "..", ""])
def test_manifest_entry_that_is_not_a_bare_name_fails(repo, entry):
    prune_on(repo)
    repo.write(repo.out / MANIFEST, json.dumps({"files": [entry]}))
    fails(repo.run(), "not a bare file name")
    assert repo.names() == [MANIFEST]


def test_listed_symlink_and_missing_file_are_handled(repo):
    prune_on(repo)
    target = repo.write(repo.consumer / "keep.txt", "x")
    (repo.out).mkdir(parents=True)
    (repo.out / "model.link.json").symlink_to(target)
    repo.write(
        repo.out / MANIFEST,
        json.dumps({"files": ["model.link.json", "model.gone.json"]}),
    )
    assert repo.run().returncode == 0
    assert (repo.out / "model.link.json").is_symlink() and target.exists()
    assert "model.gone.json" not in repo.read(MANIFEST)["files"]


def test_failed_run_leaves_files_and_manifest(repo):
    prune_on(repo)
    assert repo.run().returncode == 0
    before = {p.name: p.read_text() for p in repo.out.iterdir()}
    path = repo.consumer / "resources/team/user-role.yaml"
    path.write_text(path.read_text().replace("minute: 1000", "minute: -1"))
    assert repo.run().returncode == 1
    assert {p.name: p.read_text() for p in repo.out.iterdir()} == before


def test_a_failing_document_writes_nothing(repo):
    path = repo.consumer / "resources/team/user-role.yaml"
    path.write_text(path.read_text().replace("minute: 1000", "minute: -1"))
    assert repo.run().returncode == 1
    assert not repo.out.exists()


# --- catalog schemas --------------------------------------------------------


def test_catalog_schemas_are_not_resolved_without_a_section(repo):
    assert repo.run().returncode == 0
    assert "catalogschema.basic.json" not in repo.names()


def test_catalog_schema_is_selected_by_name_and_written_bare(repo):
    repo.config(append="  catalogSchemas:\n    include:\n      names: [basic]\n")
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert repo.read("catalogschema.basic.json") == {
        "$id": "https://schemas.example.com/basic",
        "type": "object",
        "properties": {
            "maxTokens": {"type": "integer"},
            "displayName": {"type": "string"},
        },
    }


def test_catalog_schema_terraform_output_keeps_keys(repo):
    repo.config(append="  catalogSchemas:\n    include:\n      names: [basic]\n")
    result = repo.run("--format", "tf.json")
    assert result.returncode == 0, result.stderr
    resource = repo.read("catalogschema.basic.tf.json")["resource"][
        "aidial_catalog_schema"
    ]["basic"]
    assert resource["bucket"] == "platform" and resource["path"] == "basic"
    assert json.loads(resource["schema"])["properties"]["maxTokens"] == {
        "type": "integer"
    }


def test_catalog_schema_without_an_id_names_the_document(repo):
    repo.document(
        repo.catalog / "catalogSchemas/bad.yaml",
        "CatalogSchema",
        "bad",
        "spec:\n  type: object\n",
    )
    repo.config(append="  catalogSchemas:\n    include:\n      names: [bad]\n")
    fails(repo.run(), "CatalogSchema 'bad'", "$id")


def test_catalog_schema_terraform_name_is_rejected(repo):
    repo.config(append="  catalogSchemas:\n    terraform:\n      name: x\n")
    fails(repo.run(), "resources.catalogSchemas.terraform", "was removed")


# --- keys and routes --------------------------------------------------------


def test_standalone_key_and_route_resolve_without_a_section(repo):
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert repo.read("key.ci.json")["key"] == "${var.ci_key}"
    route = repo.read("route.health.json")
    assert route["paths"] == ["/health"] and route["rewritePath"] is False


def test_key_and_route_terraform_output(repo):
    result = repo.run("--format", "tf")
    assert result.returncode == 0, result.stderr
    assert 'resource "aidial_key" "ci" {' in (repo.out / "key.ci.tf").read_text()
    route = (repo.out / "route.health.tf").read_text()
    assert 'resource "aidial_route" "health" {' in route and "name" in route


def test_key_environment_reference_is_expanded(repo):
    repo.document(
        repo.consumer / "resources/env-key.yaml",
        "Key",
        "fromenv",
        "spec:\n  key: '@{env.FIXTURE_KEY}'\n",
    )
    assert repo.run().returncode == 0
    assert repo.read("key.fromenv.json")["key"] == "k"


def test_key_terraform_name_is_rejected(repo):
    repo.config(append="  keys:\n    terraform:\n      name: x\n")
    fails(repo.run(), "resources.keys.terraform", "was removed")


# --- kinds without a Terraform resource ---------------------------------------


def _core_layer(repo):
    """Add the standalone Core-only documents as their own resourcesPath layer."""
    repo.config(
        replace={
            "resourcesPath: resources/": "resourcesPath: [resources/, core-resources/]"
        }
    )


def test_core_only_kinds_are_not_resolved_without_a_section(repo):
    assert repo.run().returncode == 0
    assert not repo.names("application*")


def test_catalog_application_is_selected_by_name(repo):
    repo.config(append="  applications:\n    include:\n      names: [chat-app]\n")
    result = repo.run("--format", "json")
    assert result.returncode == 0, result.stderr
    assert repo.read("application.chat-app.json")["displayName"] == "Chat App"


def test_application_type_schema_is_written_as_yaml_with_keys_unchanged(repo):
    repo.config(
        append="  applicationTypeSchemas:\n    include:\n      names: [basic]\n"
    )
    result = repo.run("--format", "yaml")
    assert result.returncode == 0, result.stderr
    text = (repo.out / "applicationtypeschema.basic.yaml").read_text()
    assert "$id: https://schemas.example.com/application/basic" in text
    assert "dial:applicationTypeEditorUrl:" in text


def test_application_type_schema_without_an_id_names_the_document(repo):
    repo.document(
        repo.catalog / "applicationTypeSchemas/bad.yaml",
        "ApplicationTypeSchema",
        "bad",
        "spec:\n  type: object\n",
    )
    repo.config(append="  applicationTypeSchemas:\n    include:\n      names: [bad]\n")
    fails(repo.run("-f", "json"), "ApplicationTypeSchema 'bad'", "$id")


def test_standalone_core_documents_resolve_in_their_own_layer(repo):
    _core_layer(repo)
    result = repo.run("--format", "json")
    assert result.returncode == 0, result.stderr
    assert repo.read("toolset.search.json")["transport"] == "HTTP"
    assert repo.names("interceptor.*") == ["interceptor.audit.json"]
    assert repo.names("translator.*") == ["translator.en-de.json"]


def test_standalone_toolset_as_yaml(repo):
    _core_layer(repo)
    assert repo.run("--format", "yaml").returncode == 0
    assert "toolset.search.yaml" in repo.names()


def test_terraform_run_writes_the_core_kinds_as_resources(repo):
    _core_layer(repo)
    repo.config(append="  applications:\n    include:\n      names: [chat-app]\n")
    result = repo.run("--format", "tf")
    assert result.returncode == 0, result.stderr
    assert (
        'resource "aidial_application" "chat_app"'
        in (repo.out / "application.chat-app.tf").read_text()
    )
    assert (
        'resource "aidial_toolset" "search"'
        in (repo.out / "toolset.search.tf").read_text()
    )
    assert (
        'resource "aidial_interceptor" "audit"'
        in (repo.out / "interceptor.audit.tf").read_text()
    )
    translator = (repo.out / "translator.en-de.tf").read_text()
    assert 'resource "aidial_translator" "en_de"' in translator
    assert 'in       = "openaiChatCompletions"' in translator
    assert 'base_url = "https://translators.example.com/en-de"' in translator


def test_terraform_json_writes_the_core_kinds_too(repo):
    _core_layer(repo)
    result = repo.run("--format", "tf.json")
    assert result.returncode == 0, result.stderr
    document = json.loads((repo.out / "translator.en-de.tf.json").read_text())
    body = document["resource"]["aidial_translator"]["en_de"]
    assert body["bucket"] == "platform" and body["out"] == "anthropicMessages"


def test_interceptor_outside_platform_fails(repo):
    _core_layer(repo)
    audit = repo.consumer / "core-resources/audit.yaml"
    audit.write_text(audit.read_text().replace("bucket: platform", "bucket: public"))
    fails(repo.run("--format", "json"), "Interceptor", "metadata.bucket", "platform")


def test_same_config_as_json_writes_every_document(repo):
    _core_layer(repo)
    repo.config(append="  applications:\n    include:\n      names: [chat-app]\n")
    result = repo.run("--format", "json")
    assert result.returncode == 0, result.stderr
    assert "application.chat-app.json" in repo.names()
    assert repo.names("model.*")


def test_terraform_block_is_rejected_for_core_only_kinds(repo):
    repo.config(append="  interceptors:\n    terraform:\n      name: x\n")
    fails(repo.run("-f", "json"), "resources.interceptors.terraform", "was removed")


@pytest.mark.parametrize("section", ["models", "roles", "applicationTypeSchemas"])
def test_an_empty_terraform_block_is_rejected_too(repo, section):
    if section == "models":
        repo.config(append="    terraform: {}\n")  # models is the last section
    else:
        repo.config(append=f"  {section}:\n    terraform: {{}}\n")
    result = repo.run()
    fails(result, f"resources.{section}.terraform", "resource type is fixed")
    assert "provider computes `name`" in result.stderr
    assert not repo.out.exists()


# --- schema validation ------------------------------------------------------


def _break_alpha(repo):
    """An override that gives a Model's `maxRetryAttempts` the wrong type."""
    return repo.document(
        repo.consumer / "resources/alpha-dev.yaml",
        "Model",
        "alpha.chat",
        "spec:\n  maxRetryAttempts: three\n",
    )


def test_valid_fixture_reports_nothing(repo):
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert "schema" not in result.stderr


def test_violation_warns_by_default_and_still_writes_output(repo):
    _break_alpha(repo)
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert (
        "Warning: schema: Model 'alpha.chat': spec.maxRetryAttempts: "
        "'three' is not of type 'integer'" in result.stderr
    )
    assert "model.alpha.chat.json" in repo.names()


def test_validate_error_reports_every_violation_and_writes_nothing(repo):
    _break_alpha(repo)
    repo.document(
        repo.consumer / "resources/bad-route.yaml",
        "Route",
        "bad",
        "spec:\n  order: first\n",
    )
    repo.config(append="validate: error\n")
    result = repo.run()
    fails(result, "2 schema violations", "Model 'alpha.chat'", "Route 'bad'")
    assert not repo.out.exists()


def test_validate_off_says_nothing(repo):
    _break_alpha(repo)
    repo.config(append="validate: off\n")
    result = repo.run()
    assert result.returncode == 0, result.stderr
    assert "schema" not in result.stderr


def test_validate_setting_rejects_other_values(repo):
    repo.config(append="validate: strict\n")
    fails(repo.run(), "validate must be one of warn, error, off", "'strict'")


def test_merged_document_is_checked_not_the_override_alone(repo):
    """An override without `type` is fine: the catalog document supplies it."""
    repo.document(
        repo.consumer / "resources/alpha-dev.yaml",
        "Model",
        "alpha.chat",
        "spec:\n  displayName: Alpha\n",
    )
    result = repo.run()
    assert result.returncode == 0 and "schema" not in result.stderr


def test_standalone_document_missing_a_required_property(repo):
    repo.document(
        repo.consumer / "resources/solo.yaml", "Model", "solo", "spec:\n  endpoint: e\n"
    )
    result = repo.run()
    assert "Model 'solo': spec: 'type' is a required property" in result.stderr


def test_bad_group_file_is_reported(repo):
    path = repo.consumer / "groups/acme-upstreams.yaml"
    path.write_text(path.read_text().replace("spec:", "labels:\n  tier: 3\nspec:", 1))
    repo.config(append="validate: error\n")
    result = repo.run()
    fails(result, str(path), "labels.tier")


def test_validate_flag_exits_clean_and_writes_nothing(repo):
    result = repo.run("--validate")
    assert result.returncode == 0, result.stderr
    assert "Validated 6 documents for config.yaml" in result.stdout
    assert not repo.out.exists()


def test_validate_flag_fails_on_a_violation_whatever_the_setting(repo):
    _break_alpha(repo)
    result = repo.run("--validate")
    fails(result, "1 schema violation", "Model 'alpha.chat'")
    assert not repo.out.exists()


def test_validate_flag_leaves_existing_output_alone(repo):
    assert repo.run().returncode == 0
    before = {p.name: p.read_text() for p in repo.out.iterdir()}
    stale = repo.write(repo.out / "model.stale.json", "{}")
    assert repo.run("--validate").returncode == 0
    assert stale.exists() and {p.name for p in repo.out.iterdir()} == {
        *before,
        stale.name,
    }


def test_validate_flag_with_validate_off_is_an_error(repo):
    repo.config(append="validate: off\n")
    fails(repo.run("--validate"), "--validate cannot be used with validate: off")


def test_print_schema_needs_no_config(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "resolve.py"), "--print-schema", "role"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["properties"]["kind"] == {"const": "Role"}
    assert list(tmp_path.iterdir()) == []


def test_print_schema_unknown_kind_lists_the_choices(repo):
    fails(
        repo.run("--print-schema", "catalogschema"),
        "model, role, key, route, application, toolset, interceptor, translator, "
        "alias, group",
    )


def test_print_schema_and_validate_are_exclusive(repo):
    fails(repo.run("--print-schema", "model", "--validate"), "cannot be combined")


def _application(repo, name, spec):
    repo.document(
        repo.catalog / f"applications/{name}.yaml",
        "Application",
        name,
        f"spec:\n{spec}",
        metadata=f"metadata:\n  bucket: apps\n  path: {name}\n",
    )


def test_interceptor_without_an_endpoint_is_reported(repo):
    repo.document(
        repo.catalog / "interceptors/icpt.yaml",
        "Interceptor",
        "icpt",
        "spec: {}\n",
        metadata="metadata:\n  path: icpt\n",
    )
    repo.config(append="  interceptors:\n    include:\n      names: [icpt]\n")
    result = repo.run("-f", "json")
    assert result.returncode == 0, result.stderr
    assert (
        "Warning: schema: Interceptor 'icpt': spec: 'endpoint' is a required property"
        in result.stderr
    )


def test_application_with_both_or_neither_target_is_reported(repo):
    _application(repo, "both", "  endpoint: http://a\n  applicationTypeSchemaId: s\n")
    _application(repo, "neither", "  displayName: N\n")
    _application(repo, "one", "  endpoint: http://a\n")
    repo.config(
        append="  applications:\n    include:\n      names: [both, neither, one]\n"
    )
    result = repo.run("-f", "json")
    assert result.returncode == 0, result.stderr
    assert (
        "Application 'both': spec: applicationTypeSchemaId cannot be combined"
        in result.stderr
    )
    assert "Application 'neither': spec: set endpoint, mcp, function" in result.stderr
    assert "Application 'one'" not in result.stderr


def test_application_target_rule_follows_the_validate_setting(repo):
    _application(repo, "neither", "  displayName: N\n")
    repo.config(append="  applications:\n    include:\n      names: [neither]\n")
    repo.config(append="validate: error\n")
    fails(repo.run("-f", "json"), "1 schema violation", "Application 'neither'")
    assert not repo.out.exists()
