"""Links between resources in Terraform output.

The scenarios follow the specs of the link-terraform-references change. Index
and cycle tests call terraform.py directly; the rest run the CLI over a copy of
the fixture repo, which already holds a Role `user` that a model, a key and a
route name.
"""

import dataclasses
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from test_resources import Repo, fails

import kinds
import resolve
import terraform

ROLE_LINK = "aidial_role.user.name"
SCHEMA_LINK = "aidial_catalog_schema.basic.schema_id"
SCHEMA_ID = "https://schemas.example.com/basic"


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def use_schema(repo, schema_id=SCHEMA_ID):
    """Select schema `basic` and point model beta.chat at `schema_id`."""
    repo.config(append="  catalogSchemas:\n    include:\n      names: [basic]\n")
    repo.document(
        repo.consumer / "resources/beta.yaml",
        "Model",
        "beta.chat",
        f"spec:\n  catalogSchemaId: {schema_id}\n",
    )


def run(repo, fmt):
    result = repo.run("--format", fmt)
    assert result.returncode == 0, result.stderr
    return result


def hcl(repo, name):
    return (repo.out / name).read_text()


def lists(text, attribute, *items):
    """True when `attribute` is a list of exactly `items`, however it is wrapped."""
    body = r",\s*".join(re.escape(item) for item in items)
    pattern = rf"{attribute}\s*=\s*\[\s*{body},?\s*\]"
    return re.search(pattern, text) is not None


# --- index -----------------------------------------------------------------


def placed(name):
    return {"bucket": "platform", "path": name}


def documents(*roles, schemas=()):
    found = [kinds.Resolved(kinds.ROLE, name, placed(name), {}) for name in roles]
    found += [
        kinds.Resolved(kinds.CATALOG_SCHEMA, name, placed(name), {"$id": url})
        for name, url in schemas
    ]
    return found


def test_a_role_is_found_by_its_document_name():
    index = terraform.build_link_index(documents("user"))
    assert index["Role"]["user"].expression == ROLE_LINK


def test_a_role_is_found_by_its_effective_name():
    index = terraform.build_link_index(documents("user"))
    assert index["Role"]["roles/platform/user"].expression == ROLE_LINK


def test_a_role_is_found_by_its_path_name():
    found = [
        kinds.Resolved(
            kinds.ROLE, "user", {"bucket": "platform", "path": "team.user"}, {}
        )
    ]
    index = terraform.build_link_index(found)
    assert index["Role"]["roles/platform/team.user"].expression == ROLE_LINK
    assert index["Role"]["user"].expression == ROLE_LINK


def test_a_schema_is_found_by_its_id():
    index = terraform.build_link_index(documents(schemas=[("basic", SCHEMA_ID)]))
    assert index["CatalogSchema"][SCHEMA_ID].expression == SCHEMA_LINK
    assert "basic" not in index["CatalogSchema"]


def test_kinds_without_link_values_are_not_indexed():
    found = [
        kinds.Resolved(kinds.TRANSLATOR, "t", placed("t"), {}),
        kinds.Resolved(kinds.ALIAS, "a", placed("a"), {}),
    ]
    assert terraform.build_link_index(found) == {}


def test_deployments_are_indexed_by_name_and_path():
    found = [kinds.Resolved(kinds.MODEL, "alpha.gpt", placed("gpt"), {})]
    index = terraform.build_link_index(found)["Model"]
    assert index["gpt"].expression == "aidial_model.alpha_gpt.api_name"
    assert index["alpha.gpt"].expression == index["gpt"].expression


# --- links in output -------------------------------------------------------


def test_references_are_linked_in_hcl(repo):
    use_schema(repo)
    run(repo, "tf")
    assert f"catalog_schema_id = {SCHEMA_LINK}\n" in hcl(repo, "model.beta.chat.tf")
    assert f"{ROLE_LINK}," in hcl(repo, "model.alpha.chat.tf")
    assert lists(hcl(repo, "key.ci.tf"), "roles", ROLE_LINK)
    assert f"{ROLE_LINK}," in hcl(repo, "route.health.tf")


def test_references_are_interpolations_in_terraform_json(repo):
    use_schema(repo)
    run(repo, "tf.json")

    def attrs(name, resource, label):
        return repo.read(name)["resource"][resource][label]

    beta = attrs("model.beta.chat.tf.json", "aidial_model", "beta_chat")
    assert beta["catalog_schema_id"] == "${" + SCHEMA_LINK + "}"
    key = attrs("key.ci.tf.json", "aidial_key", "ci")
    assert key["roles"] == ["${" + ROLE_LINK + "}"]
    route = attrs("route.health.tf.json", "aidial_route", "health")
    assert route["user_roles"] == ["${" + ROLE_LINK + "}"]


@pytest.mark.parametrize("fmt", ["json", "yaml"])
def test_plain_formats_are_unchanged(repo, fmt):
    use_schema(repo)
    run(repo, fmt)
    text = (repo.out / f"model.beta.chat.{fmt}").read_text()
    assert SCHEMA_ID in text
    assert "aidial_" not in text
    assert "aidial_" not in (repo.out / f"key.ci.{fmt}").read_text()


def test_an_unmatched_reference_stays_a_string_without_a_message(repo):
    use_schema(repo, "https://elsewhere.example.com/other")
    result = run(repo, "tf")
    assert 'catalog_schema_id = "https://elsewhere.example.com/other"' in hcl(
        repo, "model.beta.chat.tf"
    )
    assert result.stderr == ""


def test_a_list_links_per_element(repo):
    repo.document(
        repo.consumer / "resources/team/health-route.yaml",
        "Route",
        "health",
        "spec:\n  paths: [/health]\n  userRoles: [user, external]\n",
    )
    run(repo, "tf")
    text = hcl(repo, "route.health.tf")
    assert text.index(ROLE_LINK) < text.index('"external"')
    run(repo, "tf.json")
    roles = repo.read("route.health.tf.json")["resource"]["aidial_route"]["health"][
        "user_roles"
    ]
    assert roles == ["${" + ROLE_LINK + "}", "external"]


def test_a_role_is_linked_by_its_path_name(repo):
    repo.document(
        repo.consumer / "resources/team/user-role.yaml",
        "Role",
        "user",
        "spec:\n  limits: {}\n",
        metadata="metadata:\n  path: team.user\n",
    )
    repo.document(
        repo.consumer / "resources/team/ci-key.yaml",
        "Key",
        "ci",
        "spec:\n  key: k\n  roles: [roles/platform/team.user]\n",
    )
    run(repo, "tf")
    assert lists(hcl(repo, "key.ci.tf"), "roles", ROLE_LINK)


def test_setting_off_keeps_strings(repo):
    use_schema(repo)
    repo.config(append="\nterraform:\n  linkReferences: false\n")
    run(repo, "tf")
    assert f'catalog_schema_id = "{SCHEMA_ID}"' in hcl(repo, "model.beta.chat.tf")
    assert lists(hcl(repo, "key.ci.tf"), "roles", '"user"')
    run(repo, "tf.json")
    key = repo.read("key.ci.tf.json")["resource"]["aidial_key"]["ci"]
    assert key["roles"] == ["user"]


def test_links_with_a_provider_schema(repo):
    use_schema(repo)
    repo.config(append="\nterraform:\n  schema: ../provider-schema.json\n")
    run(repo, "tf")
    assert f"catalog_schema_id = {SCHEMA_LINK}\n" in hcl(repo, "model.beta.chat.tf")
    assert lists(hcl(repo, "key.ci.tf"), "roles", ROLE_LINK)


def test_schema_id_with_an_expanded_variable_links(repo):
    use_schema(repo, "https://s.example.com/basic")
    path = repo.catalog / "catalogSchemas/basic.yaml"
    path.write_text(
        path.read_text().replace(SCHEMA_ID, '"@{env.FIXTURE_ENV}.example/x"')
    )
    repo.document(
        repo.consumer / "resources/beta.yaml",
        "Model",
        "beta.chat",
        "spec:\n  catalogSchemaId: dev.example/x\n",
    )
    run(repo, "tf")
    assert f"catalog_schema_id = {SCHEMA_LINK}\n" in hcl(repo, "model.beta.chat.tf")


# --- cycles ----------------------------------------------------------------

TOPIC_ROLE = dataclasses.replace(
    kinds.ROLE, validate=None, references=(kinds.Reference("topics", "Role"),)
)


def test_a_cycle_names_its_resources():
    # kinds.ROLE links nothing, so a copy that lets roles name each other
    # stands in for a future reference field.
    found = [kinds.Resolved(TOPIC_ROLE, n, placed(n), {}) for n in ("a", "b")]
    links = terraform.LinkContext(terraform.build_link_index(found))
    for name, other in (("a", "b"), ("b", "a")):
        terraform.link_references({"topics": [other]}, TOPIC_ROLE, name, links)
    with pytest.raises(terraform.TerraformError) as error:
        terraform.check_no_cycles(links)
    assert "Role 'a'" in str(error.value) and "Role 'b'" in str(error.value)


def test_a_chain_is_not_a_cycle():
    found = [kinds.Resolved(TOPIC_ROLE, n, placed(n), {}) for n in ("a", "b", "c")]
    links = terraform.LinkContext(terraform.build_link_index(found))
    terraform.link_references({"topics": ["b"]}, TOPIC_ROLE, "a", links)
    terraform.link_references({"topics": ["c"]}, TOPIC_ROLE, "b", links)
    terraform.check_no_cycles(links)


def test_a_cycle_fails_the_run_and_writes_nothing(repo, monkeypatch, capsys):
    patched = tuple(TOPIC_ROLE if kind is kinds.ROLE else kind for kind in kinds.KINDS)
    monkeypatch.setattr(kinds, "KINDS", patched)
    for name, other in (("ra", "rb"), ("rb", "ra")):
        repo.document(
            repo.consumer / f"resources/{name}.yaml",
            "Role",
            name,
            f"spec:\n  topics: [{other}]\n",
        )
    monkeypatch.chdir(repo.consumer)
    monkeypatch.setenv("FIXTURE_KEY", "k")
    monkeypatch.setenv("FIXTURE_ENV", "dev")
    code = resolve.main(["--config", "config.yaml", "--format", "tf"])
    assert code == 1
    err = capsys.readouterr().err
    assert "Role 'ra'" in err and "Role 'rb'" in err
    assert not repo.out.exists()


def test_a_cycle_is_ignored_when_linking_is_off(repo, monkeypatch):
    patched = tuple(TOPIC_ROLE if kind is kinds.ROLE else kind for kind in kinds.KINDS)
    monkeypatch.setattr(kinds, "KINDS", patched)
    for name, other in (("ra", "rb"), ("rb", "ra")):
        repo.document(
            repo.consumer / f"resources/{name}.yaml",
            "Role",
            name,
            f"spec:\n  topics: [{other}]\n",
        )
    repo.config(append="\nterraform:\n  linkReferences: false\n")
    monkeypatch.chdir(repo.consumer)
    monkeypatch.setenv("FIXTURE_KEY", "k")
    monkeypatch.setenv("FIXTURE_ENV", "dev")
    assert resolve.main(["--config", "config.yaml", "--format", "tf"]) == 0


def test_a_non_boolean_setting_fails_the_run(repo):
    repo.config(append="\nterraform:\n  linkReferences: nope\n")
    fails(repo.run(), "terraform.linkReferences")


# --- alias targets and the other new kinds -------------------------------------


def alias_run(repo, fmt, target="models/alpha.chat"):
    repo.document(
        repo.consumer / "resources/fast.yaml",
        "Alias",
        "fast",
        f"spec:\n  presentAs: model\n  target:\n    path: {target}\n  userRoles: [user]\n",
    )
    return run(repo, fmt)


def test_alias_target_is_a_template_in_hcl(repo):
    alias_run(repo, "tf")
    text = hcl(repo, "alias.fast.tf")
    assert 'target_path = "models/${aidial_model.alpha_chat.api_name}"' in text
    assert f"{ROLE_LINK}," in text


def test_alias_target_is_the_same_string_in_terraform_json(repo):
    alias_run(repo, "tf.json")
    body = repo.read("alias.fast.tf.json")["resource"]["aidial_alias"]["fast"]
    assert body["target_path"] == "models/${aidial_model.alpha_chat.api_name}"
    assert body["present_as"] == "model"


def test_alias_target_outside_the_run_stays_literal(repo):
    alias_run(repo, "tf", target="models/elsewhere")
    assert 'target_path = "models/elsewhere"' in hcl(repo, "alias.fast.tf")


def test_alias_target_in_plain_formats_is_unchanged(repo):
    alias_run(repo, "json")
    assert repo.read("alias.fast.json")["target"] == {"path": "models/alpha.chat"}


def test_alias_target_counts_as_a_dependency_for_cycles():
    links = terraform.LinkContext(
        terraform.build_link_index(
            [kinds.Resolved(kinds.MODEL, "gpt", placed("gpt"), {})]
        )
    )
    body = {"target_path": "models/gpt"}
    terraform.link_references(body, kinds.ALIAS, "fast", links)
    assert isinstance(body["target_path"], terraform.TerraformTemplate)
    assert links.edges == {("Alias", "fast"): {("Model", "gpt")}}


def test_application_links_to_its_type_schema():
    schema = kinds.Resolved(
        kinds.APPLICATION_TYPE_SCHEMA, "quick", placed("quick"), {"$id": "https://s/q"}
    )
    links = terraform.LinkContext(terraform.build_link_index([schema]))
    body = {"application_type_schema_id": "https://s/q"}
    terraform.link_references(body, kinds.APPLICATION, "app", links)
    assert body["application_type_schema_id"].expression == (
        "aidial_application_type_schema.quick.schema_id"
    )
