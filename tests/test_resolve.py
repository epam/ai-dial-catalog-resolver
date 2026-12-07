"""Unit tests for the resolver's semantics.

Weighted toward the places where a plain-Python reading diverges from the jq
original, since those are what the port could silently get wrong: `//` falling
back on `false`, `keys` being sorted, `null` deleting on merge, and YAML 1.1
implicit resolvers that would rewrite catalog values.
"""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import kinds
import resolve
import yamlcore

# --- jq shims --------------------------------------------------------------


def test_alt_falls_back_on_false_not_just_null():
    # jq's `//` treats false as absent; a plain `or` would too, but `if x is
    # None` would not -- this is the distinction the shim exists for.
    assert resolve.alt(False, "fallback") == "fallback"
    assert resolve.alt(None, "fallback") == "fallback"
    assert resolve.alt(0, "fallback") == 0
    assert resolve.alt("", "fallback") == ""


@pytest.mark.parametrize(
    "value,expected",
    [
        ("plain", "plain"),
        (5, "5"),
        (True, "true"),
        (None, "null"),
        ([1, 2], "[1,2]"),
        ({"a": 1}, '{"a":1}'),
    ],
)
def test_tostring_matches_jq(value, expected):
    assert resolve.tostring(value) == expected


def test_getpath_returns_none_through_missing_and_non_dict():
    document = {"spec": {"name": "x"}, "scalar": "s"}
    assert resolve.getpath(document, ["spec", "name"]) == "x"
    assert resolve.getpath(document, ["spec", "absent"]) is None
    assert resolve.getpath(document, ["scalar", "deeper"]) is None
    assert resolve.getpath(document, ["nope", "deeper"]) is None


# --- path settings -----------------------------------------------------------


def test_path_setting_falls_back_to_the_defaults():
    assert resolve.path_setting({}, "resourcesPath") == "resources/"
    assert resolve.path_setting({}, "output", "path") == "resolved/"


def test_link_references_defaults_to_true():
    assert resolve.link_references({}) is True
    assert resolve.link_references({"terraform": {"schema": "s.json"}}) is True
    assert resolve.link_references({"terraform": None}) is True


def test_link_references_false_is_a_value_not_an_absent_setting():
    # setting() would read `false` as unset and hand back the default.
    assert resolve.link_references({"terraform": {"linkReferences": False}}) is False
    assert resolve.link_references({"terraform": {"linkReferences": True}}) is True


@pytest.mark.parametrize("value", ["yes", 0, 1, [], {}])
def test_link_references_rejects_a_non_boolean(value):
    with pytest.raises(resolve.ResolveError, match="terraform.linkReferences"):
        resolve.link_references({"terraform": {"linkReferences": value}})


def test_path_setting_explicit_value_wins():
    config = {"output": {"path": "custom/"}}
    assert resolve.path_setting(config, "output", "path") == "custom/"


# --- merge -----------------------------------------------------------------


def test_null_on_the_right_deletes_the_key():
    assert resolve.deep_merge({"a": 1, "b": 2}, {"b": None}) == {"a": 1}


def test_deleting_an_absent_key_is_a_no_op():
    assert resolve.deep_merge({"a": 1}, {"missing": None}) == {"a": 1}


def test_arrays_replace_rather_than_concatenate():
    assert resolve.deep_merge({"xs": [1, 2, 3]}, {"xs": [9]}) == {"xs": [9]}


def test_maps_merge_recursively():
    left = {"spec": {"a": 1, "nested": {"keep": 1, "drop": 2}}}
    right = {"spec": {"b": 2, "nested": {"drop": None}}}
    assert resolve.deep_merge(left, right) == {
        "spec": {"a": 1, "nested": {"keep": 1}, "b": 2}
    }


def test_new_keys_append_in_right_hand_order():
    merged = resolve.deep_merge({"a": 1}, {"z": 2, "b": 3})
    assert list(merged) == ["a", "z", "b"]


def test_merge_does_not_alias_the_right_hand_value():
    """Regression: one fragment merged into many models must not be shared.

    jq values are immutable, so the shell version could alias freely. Here a
    shared `upstreams` list meant an in-place change to one model showed up in
    every other.
    """
    fragment = {"spec": {"upstreams": [{"endpoint": "shared"}]}}
    first = resolve.deep_merge({"name": "a"}, fragment)
    second = resolve.deep_merge({"name": "b"}, fragment)

    first["spec"]["upstreams"][0]["endpoint"] = "changed"

    assert second["spec"]["upstreams"][0]["endpoint"] == "shared"
    assert fragment["spec"]["upstreams"][0]["endpoint"] == "shared"


# --- selectors -------------------------------------------------------------


def test_equality_and_negation():
    document = {"labels": {"adapter": "dial"}}
    assert resolve.clause_matches(document, '.labels.adapter == "dial"')
    assert not resolve.clause_matches(document, '.labels.adapter != "dial"')
    assert resolve.clause_matches(document, '.labels.adapter != "openai"')


def test_glob_wildcard():
    document = {"name": "openai.gpt-5.2-2025-12-11-reasoning"}
    assert resolve.clause_matches(document, '.name == "*-reasoning"')
    assert not resolve.clause_matches(document, '.name == "*-thinking"')


def test_glob_escapes_regex_metacharacters():
    # "." must stay literal, or "gpt-4.1" would also match "gpt-4x1".
    assert resolve.glob_to_regex("gpt-4.1").fullmatch("gpt-4.1")
    assert not resolve.glob_to_regex("gpt-4.1").fullmatch("gpt-4x1")
    assert resolve.glob_to_regex("a+b(c)").fullmatch("a+b(c)")


def test_missing_field_compares_as_empty_string():
    assert resolve.clause_matches({}, '.labels.absent == ""')
    assert not resolve.clause_matches({}, '.labels.absent == "x"')


def test_false_collapses_to_empty_like_jq_alt_empty():
    """`getpath(...) // empty` swallows false, so `== "false"` never matches."""
    document = {"labels": {"golden": False}}
    assert not resolve.clause_matches(document, '.labels.golden == "false"')
    assert resolve.clause_matches(document, '.labels.golden == ""')


def test_true_stringifies():
    assert resolve.clause_matches(
        {"labels": {"golden": True}}, '.labels.golden == "true"'
    )


def test_chained_clauses_all_must_match():
    document = {"kind": "Model", "labels": {"provider": "azure-openai"}}
    assert resolve.selector_matches(
        document, '.labels.provider == "azure-openai" && .kind == "Model"'
    )
    assert not resolve.selector_matches(
        document, '.labels.provider == "azure-openai" && .kind == "Role"'
    )


def test_unsupported_selector_is_loud():
    # Inherited limit: the path charset has no "-".
    with pytest.raises(resolve.ResolveError, match="unsupported selector"):
        resolve.clause_matches({}, '.labels.cost-center == "ml"')


# --- selection defaults ----------------------------------------------------


def test_empty_include_matches_everything_empty_exclude_matches_nothing():
    document = {"name": "anything"}
    assert resolve.matches_selection(document, [], "", True)
    assert not resolve.matches_selection(document, [], "", False)


def test_names_and_select_are_ored():
    document = {"name": "listed", "labels": {"adapter": "dial"}}
    assert resolve.matches_selection(
        document, ["listed"], '.labels.adapter == "nope"', False
    )
    assert resolve.matches_selection(
        document, ["other"], '.labels.adapter == "dial"', False
    )
    assert not resolve.matches_selection(
        document, ["other"], '.labels.adapter == "nope"', False
    )


def test_group_rule_with_neither_names_nor_select_matches_every_document():
    assert resolve.rule_matches({"name": "x"}, {"name": "some-group"})


def test_group_rule_with_names_or_select_matches_only_those():
    assert resolve.rule_matches({"name": "x"}, {"name": "g", "names": ["x"]})
    assert not resolve.rule_matches({"name": "y"}, {"name": "g", "names": ["x"]})
    assert not resolve.rule_matches(
        {"name": "y"}, {"name": "g", "select": '.name == "x"'}
    )


# --- references and secrets -----------------------------------------------


def expand(document):
    return resolve.expand_references(document, "doc")


@pytest.mark.parametrize(
    "text", ["@{run.env}", "@{run.nope}", "@{run.}", "x-@{run.env}-y"]
)
def test_run_references_fail(text):
    with pytest.raises(resolve.ResolveError) as error:
        resolve.expand_references({"k": text}, "doc")
    assert "doc" in str(error.value) and "@{env.NAME}" in str(error.value)


def test_run_reference_is_not_read_from_the_document():
    document = {"run": {"env": "from-document"}, "k": "@{run.env}"}
    with pytest.raises(resolve.ResolveError, match="no longer supported"):
        resolve.expand_references(document, "doc")


def test_setting_expands_process_variables(monkeypatch):
    monkeypatch.setenv("OUT_ROOT", "build")
    text = "@{env.OUT_ROOT}/dev/"
    assert resolve.expand_setting(text, "output.path") == "build/dev/"


def test_setting_rejects_run_references():
    with pytest.raises(resolve.ResolveError, match="output.path"):
        resolve.expand_setting("resolved/@{run.env}/", "output.path")


@pytest.mark.parametrize(
    "text,replacement",
    [
        ("resolved/{env}/", "a literal environment name or @{env.NAME}"),
        ("{name}", "a literal environment name or @{env.NAME}"),
        ("x-{spec.overrideName}", "a literal environment name or @{env.NAME}"),
    ],
)
def test_setting_rejects_legacy_placeholders(text, replacement):
    with pytest.raises(resolve.ResolveError) as error:
        resolve.expand_setting(text, "output.path")
    assert "output.path" in str(error.value) and replacement in str(error.value)


def test_setting_accepts_the_new_spelling_of_a_legacy_placeholder(monkeypatch):
    monkeypatch.setenv("TARGET", "dev")
    assert resolve.expand_setting("@{env.TARGET}", "output.path") == "dev"


def test_env_reference_is_expanded(monkeypatch):
    monkeypatch.setenv("AI_PROXY_KEY", "s3cret")
    document = {"spec": {"upstreams": [{"key": "Bearer @{env.AI_PROXY_KEY}"}]}}
    assert expand(document)["spec"]["upstreams"][0]["key"] == "Bearer s3cret"


def test_unset_env_reference_fails_loudly(monkeypatch):
    monkeypatch.delenv("DEFINITELY_UNSET", raising=False)
    with pytest.raises(resolve.ResolveError, match=r"env var \$DEFINITELY_UNSET"):
        resolve.expand_references({"k": "@{env.DEFINITELY_UNSET}"}, "some-model")


def test_empty_env_value_is_valid(monkeypatch):
    monkeypatch.setenv("EMPTY_VAR", "")
    assert expand({"k": "a@{env.EMPTY_VAR}b"}) == {"k": "ab"}


def test_env_value_is_not_rescanned(monkeypatch):
    monkeypatch.setenv("TRICKY", "@{spec.name}")
    assert expand({"spec": {"name": "x"}, "k": "@{env.TRICKY}"})["k"] == "@{spec.name}"


def test_legacy_dollar_env_syntax_passes_through(monkeypatch):
    monkeypatch.setenv("API_KEY", "abc")
    assert expand({"k": "${env.API_KEY}"}) == {"k": "${env.API_KEY}"}


def test_foreign_placeholders_pass_through():
    text = "${var.region}/{{ .Values.name }}/%{if x}/{env}"
    assert expand({"k": text}) == {"k": text}


def test_escape_emits_literal_reference(monkeypatch):
    monkeypatch.delenv("KEEP", raising=False)
    assert expand({"k": "@@{env.KEEP}"}) == {"k": "@{env.KEEP}"}


@pytest.mark.parametrize("text", ["@{spec.name", "@{}", "@{ }", "@{env.}", "@{a b}"])
def test_malformed_reference_fails(text):
    with pytest.raises(resolve.ResolveError):
        expand({"spec": {"name": "x"}, "k": text})


def test_field_reference_to_sibling():
    document = {"spec": {"displayName": "GPT", "tag": "@{spec.displayName} (prod)"}}
    assert expand(document)["spec"]["tag"] == "GPT (prod)"


def test_field_reference_chain():
    assert expand({"a": "@{b}", "b": "@{c}", "c": "x"})["a"] == "x"


def test_whole_string_reference_keeps_scalar_type():
    document = {
        "spec": {"max": 4096, "ref": "@{spec.max}", "on": True, "f": "@{spec.on}"}
    }
    result = expand(document)["spec"]
    assert result["ref"] == 4096 and result["f"] is True


def test_embedded_reference_stringifies():
    assert expand({"spec": {"max": 4096}, "k": "max-@{spec.max}"})["k"] == "max-4096"


def test_missing_field_reference_fails():
    with pytest.raises(resolve.ResolveError, match="spec.nope"):
        expand({"k": "@{spec.nope}"})


def test_non_scalar_field_reference_fails():
    with pytest.raises(resolve.ResolveError, match="scalar"):
        expand({"spec": {"m": {"a": 1}}, "k": "@{spec.m}"})


def test_reference_cycle_fails():
    with pytest.raises(resolve.ResolveError, match="cycle"):
        expand({"a": "@{b}", "b": "@{a}"})


def test_references_expand_inside_lists_but_not_keys():
    document = {"name": "n", "list": ["@{name}"], "@{name}": 1}
    assert expand(document) == {"name": "n", "list": ["n"], "@{name}": 1}


# --- role value validation -------------------------------------------------


@pytest.mark.parametrize("value", [0, 5, 64000000])
def test_non_negative_integers_are_valid(value):
    assert kinds._bad_limit_keys({"minute": value}, True) == []


@pytest.mark.parametrize("value", [-1, 1.5, None, [], {}, True, "nope"])
def test_invalid_limit_values_are_rejected(value):
    assert kinds._bad_limit_keys({"minute": value}, True) == ["minute"]


def test_unlimited_allowed_for_limits_but_not_share():
    assert kinds._bad_limit_keys({"week": "unlimited"}, True) == []
    assert kinds._bad_limit_keys({"week": "unlimited"}, False) == ["week"]


# --- YAML 1.2 core schema --------------------------------------------------


def test_dates_stay_strings(tmp_path):
    """YAML 1.1 would give datetime.date, which json.dumps cannot serialise."""
    path = tmp_path / "m.yaml"
    path.write_text("displayVersion: 2025-08-07\n")
    assert yamlcore.load(path) == {"displayVersion": "2025-08-07"}


@pytest.mark.parametrize(
    "literal,expected",
    [
        # Every expectation below was captured from `yq -o=json` on the same
        # literal, so this table is the go-yaml behaviour the port must keep.
        ("22", 22),
        ("022", 22),  # decimal, NOT octal -- PyYAML 1.1 would give 18
        ("1_000", 1000),
        ("0x1f", 31),
        ("0XFF", 255),
        ("0o17", 15),
        ("-5", -5),
        ("+7", 7),
        ("1:30", "1:30"),  # sexagesimal is a string, not 90
        ("1.5", 1.5),
        ("1e3", 1000.0),
        ("1.2e-3", 0.0012),
        (".5", 0.5),
        ("5.", 5.0),
        ("2025-08-07", "2025-08-07"),
        ("2025-08-07T10:00:00Z", "2025-08-07T10:00:00Z"),
        ("yes", "yes"),
        ("no", "no"),
        ("on", "on"),
        ("off", "off"),
        ("y", "y"),
        ("true", True),
        ("TRUE", True),
        ("null", None),
        ("~", None),
        ("", None),
        ('"0.00000125"', "0.00000125"),
        ("1.0", 1.0),
    ],
)
def test_core_schema_scalars(tmp_path, literal, expected):
    path = tmp_path / "m.yaml"
    path.write_text(f"value: {literal}\n")
    assert yamlcore.load(path)["value"] == expected


def test_yaml_output_round_trips(tmp_path):
    data = {
        "n": 1,
        "version": "2025-08-07",
        "price": "0.00000125",
        "flag": "no",
        "list": [{"k": "v"}],
        "empty": {},
    }
    path = tmp_path / "out.yaml"
    path.write_text(yamlcore.dump(data))
    assert yamlcore.load(path) == data
