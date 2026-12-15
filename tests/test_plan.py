from __future__ import annotations

import json

import pytest
from conftest import PLANS, plan_of, raw_plan, rc

from reviewer.plan import SENSITIVE, PlanError, load_plan, normalize_actions, parse_plan, sensitive_values


@pytest.mark.parametrize(
    ("actions", "expected"),
    [
        (["no-op"], "no-op"),
        (["create"], "create"),
        (["update"], "update"),
        (["delete"], "delete"),
        (["delete", "create"], "replace"),
        (["create", "delete"], "replace"),
        (["read"], "read"),
        (["forget"], "forget"),
    ],
)
def test_actions_are_normalized(actions, expected):
    assert normalize_actions(actions) == expected


def test_unknown_action_list_is_an_error():
    with pytest.raises(PlanError, match="unknown action"):
        normalize_actions(["create", "update"])


def test_every_fixture_loads_and_is_plan_format_1():
    for path in sorted(PLANS.glob("*.json")):
        plan = load_plan(path)
        assert plan.format_version.startswith("1.")
        assert plan.changes, path.name


def test_state_json_and_binary_plans_are_rejected(tmp_path):
    with pytest.raises(PlanError, match="format_version"):
        parse_plan({"values": {}})
    with pytest.raises(PlanError, match="state JSON"):
        parse_plan({"format_version": "1.0", "values": {}})
    with pytest.raises(PlanError, match="format_version 2.0"):
        parse_plan({"format_version": "2.0", "resource_changes": []})
    binary = tmp_path / "tfplan"
    binary.write_bytes(b"PK\x03\x04 not json")
    with pytest.raises(PlanError, match="terraform show -json"):
        load_plan(binary)
    with pytest.raises(PlanError, match="not found"):
        load_plan(tmp_path / "missing.json")


def test_sensitive_leaves_are_replaced_at_load_and_changes_recorded():
    data = plan_of(
        rc(
            "azurerm_key_vault_secret.k",
            ["update"],
            before={"name": "k", "value": "old-secret-value"},
            after={"name": "k", "value": "new-secret-value"},
            before_sensitive={"value": True},
            after_sensitive={"value": True},
        )
    )
    c = parse_plan(data).changes[0]
    assert c.before["value"] == SENSITIVE and c.after["value"] == SENSITIVE
    assert c.sensitive_changes == ["value"]
    assert "secret-value" not in json.dumps([c.before, c.after])


def test_unchanged_sensitive_value_is_not_reported():
    data = plan_of(
        rc(
            "azurerm_key_vault_secret.k",
            ["update"],
            before={"value": "same", "tags": {}},
            after={"value": "same", "tags": {"a": "b"}},
            before_sensitive={"value": True},
            after_sensitive={"value": True},
        )
    )
    assert parse_plan(data).changes[0].sensitive_changes == []


def test_nested_sensitive_values_in_blocks_are_hidden():
    data = plan_of(
        rc(
            "azurerm_linux_web_app.a",
            ["update"],
            before={"site_config": [{"application_stack": [{"docker_registry_password": "p1"}]}]},
            after={"site_config": [{"application_stack": [{"docker_registry_password": "p2"}]}]},
            before_sensitive={"site_config": [{"application_stack": [{"docker_registry_password": True}]}]},
            after_sensitive={"site_config": [{"application_stack": [{"docker_registry_password": True}]}]},
        )
    )
    c = parse_plan(data).changes[0]
    assert c.sensitive_changes == ["site_config[0].application_stack[0].docker_registry_password"]
    assert "p2" not in json.dumps(c.after)


def test_data_sources_are_ignored():
    entry = rc("data.azurerm_client_config.current", ["read"], after={})
    entry["mode"] = "data"
    assert parse_plan(plan_of(entry)).changes == []


def test_sensitive_values_finds_resource_values_and_sensitive_variables():
    values = sensitive_values(raw_plan("mixed-release"))
    assert "rotated-fixture-secret-7f3a9c" in values
    assert "fixture-signing-key-base-0001" in values
    assert any(v.startswith("FAKE-SENSITIVE-") for v in values)


def test_fixture_resource_addresses_exist_in_their_configuration():
    """Each fixture is a plan of infra/ plus its scenario: every changed
    address is declared in the plan's own configuration block."""
    for path in sorted(PLANS.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        declared = {r["address"] for r in data["configuration"]["root_module"]["resources"]}
        for change in data["resource_changes"]:
            assert change["address"].split("[")[0] in declared, (path.name, change["address"])
