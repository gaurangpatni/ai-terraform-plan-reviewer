from __future__ import annotations

import pytest
from conftest import PLANS, ROOT, rc

from reviewer.cost import PriceBook, PriceNotFound, disk_tier, estimate, plan_cost
from reviewer.plan import load_plan, parse_plan

BOOK = PriceBook(ROOT / "pricing" / "azure-retail-prices-2026-12-05.json")
GWC = "germanywestcentral"


def test_snapshot_is_dated_and_records_its_queries():
    assert BOOK.retrieved == "2026-12-05"
    assert BOOK.currency == "EUR"
    assert len(BOOK.meta["queries"]) == 5


def test_app_service_plan_price_per_instance():
    e = estimate(
        BOOK, "azurerm_service_plan", {"sku_name": "P0v3", "os_type": "Linux", "worker_count": 2, "location": GWC}
    )
    assert e.monthly == pytest.approx(0.0811 * 730 * 2)
    assert "2 x P0v3" in e.lines[0]


def test_windows_or_other_plans_are_not_priced():
    e = estimate(
        BOOK, "azurerm_service_plan", {"sku_name": "P0v3", "os_type": "Windows", "worker_count": 1, "location": GWC}
    )
    assert e.error and "Linux Premium v3" in e.error


def test_vm_compute_plus_os_disk():
    vm = {
        "size": "Standard_D4s_v5",
        "location": GWC,
        "os_disk": [{"storage_account_type": "StandardSSD_LRS", "disk_size_gb": 64}],
    }
    e = estimate(BOOK, "azurerm_linux_virtual_machine", vm)
    assert e.monthly == pytest.approx(0.2097 * 730 + 4.3754)


@pytest.mark.parametrize(
    ("kind", "size", "tier"),
    [
        ("StandardSSD_LRS", 64, "E6 LRS"),
        ("Premium_LRS", 128, "P10 LRS"),
        ("Premium_LRS", 100, "P10 LRS"),
        ("Standard_LRS", 4, "S1 LRS"),
    ],
)
def test_disk_tiers(kind, size, tier):
    assert disk_tier(kind, size) == tier


def test_disk_tier_errors():
    with pytest.raises(PriceNotFound):
        disk_tier("UltraSSD_LRS", 64)
    with pytest.raises(PriceNotFound):
        disk_tier("Premium_LRS", 100000)


def test_missing_meter_is_an_error_not_zero():
    e = estimate(
        BOOK, "azurerm_managed_disk", {"disk_size_gb": 32, "storage_account_type": "Premium_LRS", "location": GWC}
    )
    assert e.error and e.monthly == 0


def test_public_ip_and_free_types():
    assert estimate(BOOK, "azurerm_public_ip", {"sku": "Standard", "location": GWC}).monthly == pytest.approx(
        0.0046 * 730
    )
    assert estimate(BOOK, "azurerm_network_security_group", {"name": "x"}) is None


def test_unknown_values_are_reported_not_guessed():
    e = estimate(BOOK, "azurerm_service_plan", {"sku_name": None, "os_type": "Linux", "worker_count": 1})
    assert e.error == "SKU or instance count only known after apply"


def test_plan_cost_of_fixtures():
    scale = plan_cost(BOOK, load_plan(PLANS / "scale-out.json").changes, [])
    assert (scale.before, scale.after, scale.delta) == (118.41, 177.61, 59.2)
    vm = plan_cost(BOOK, load_plan(PLANS / "debug-vm.json").changes, [])
    assert vm.delta == 160.81 and not vm.errors


def test_deletes_lower_the_estimate_and_usage_based_types_are_listed():
    plan = parse_plan(
        {
            "format_version": "1.2",
            "resource_changes": [
                rc("azurerm_public_ip.p", ["delete"], before={"sku": "Standard", "location": GWC}),
                rc("azurerm_storage_account.s", ["create"], after={"name": "s"}),
            ],
        }
    )
    c = plan_cost(BOOK, plan.changes, ["azurerm_storage_account"])
    assert c.delta == pytest.approx(-3.36, abs=0.01)
    assert c.not_estimated == ["azurerm_storage_account.s"]
