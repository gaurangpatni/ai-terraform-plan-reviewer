"""Monthly list-price estimate of the resources a plan creates, changes or deletes.

Prices come from a committed, dated Azure Retail Prices snapshot
(pricing/azure-retail-prices-<date>.json, the API's item shape), so the same
plan always gets the same number and CI needs no network. The approach and
the snapshot come from the companion project azure-finops-guardrails; this
module prices plan values instead of .tf files.

Priced: Linux App Service plans (Premium v3), Linux VMs (compute + OS disk),
managed disks, Standard public IPs. Usage-based types (storage, Key Vault,
Log Analytics) are listed as not estimated; everything else is treated as
having no hourly price of its own (NSGs, VNets, role assignments ...).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from reviewer.plan import ResourceChange

HOURS_PER_MONTH = 730
DISK_TIERS = [(4, 1), (8, 2), (16, 3), (32, 4), (64, 6), (128, 10), (256, 15), (512, 20), (1024, 30), (2048, 40)]


class PriceNotFound(Exception):
    """The snapshot has no price for a meter this resource needs."""


@dataclass(frozen=True)
class Price:
    meter_name: str
    product_name: str
    unit_price: float
    unit: str


class PriceBook:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.meta = data.get("snapshot", {})
        self.items = [i for i in data["Items"] if i.get("type") == "Consumption"]
        self.currency = self.meta.get("currencyCode", "USD")
        self.retrieved = self.meta.get("retrieved", "unknown date")
        self.region = self.meta.get("region", "")

    def _one(self, what: str, **match: Any) -> Price:
        hits = [
            i
            for i in self.items
            if float(i.get("tierMinimumUnits", 0.0)) == 0.0 and all(i.get(k) == v for k, v in match.items())
        ]
        if len(hits) != 1:
            raise PriceNotFound(f"no price for {what} in {self.path.name}")
        i = hits[0]
        return Price(i["meterName"], i["productName"], float(i["retailPrice"]), i["unitOfMeasure"])

    def linux_vm(self, region: str, size: str) -> Price:
        hits = [
            i
            for i in self.items
            if i.get("armRegionName") == region
            and i.get("serviceName") == "Virtual Machines"
            and i.get("armSkuName", "").lower() == size.lower()
            and not i.get("productName", "").endswith("Windows")
            and not i.get("meterName", "").endswith(("Spot", "Low Priority"))
        ]
        if len(hits) != 1:
            raise PriceNotFound(f"no Linux pay-as-you-go price for VM size {size} in {region}")
        return self._one(f"VM {size}", meterId=hits[0]["meterId"])

    def managed_disk(self, region: str, tier: str) -> Price:
        product = {
            "P": "Premium SSD Managed Disks",
            "E": "Standard SSD Managed Disks",
            "S": "Standard HDD Managed Disks",
        }
        return self._one(f"disk {tier}", armRegionName=region, productName=product[tier[0]], meterName=f"{tier} Disk")

    def public_ip(self, region: str) -> Price:
        return self._one("Standard static public IP", armRegionName=region, meterName="Standard IPv4 Static Public IP")

    def app_service_plan(self, region: str, sku: str, os_type: str) -> Price:
        if os_type.lower() != "linux" or not (sku.startswith("P") and sku.endswith("v3")):
            raise PriceNotFound(f"App Service plan {sku} ({os_type}): only Linux Premium v3 is mapped")
        return self._one(
            f"App Service plan {sku}",
            armRegionName=region,
            productName="Azure App Service Premium v3 Plan - Linux",
            skuName=sku,
        )


@dataclass
class Estimate:
    monthly: float = 0.0
    lines: list[str] = field(default_factory=list)
    error: str = ""  # set when the resource has a price but it could not be worked out


def disk_tier(storage_type: str, size_gb: float) -> str:
    letter = {"premium_lrs": "P", "standardssd_lrs": "E", "standard_lrs": "S"}.get(storage_type.lower())
    if not letter:
        raise PriceNotFound(f"disk type {storage_type} is not mapped")
    for limit, n in DISK_TIERS:
        if size_gb <= limit:
            return f"{letter}{n} LRS"
    raise PriceNotFound(f"disk of {size_gb} GB is larger than the mapped tiers")


def estimate(book: PriceBook, rtype: str, values: Any) -> Estimate | None:
    """Monthly estimate of one resource's values; None if the type has no own price."""
    if not isinstance(values, dict):
        return None
    region = str(values.get("location") or book.region)
    try:
        if rtype == "azurerm_service_plan":
            sku, workers = values.get("sku_name"), values.get("worker_count")
            if not isinstance(sku, str) or not isinstance(workers, (int, float)):
                return Estimate(error="SKU or instance count only known after apply")
            p = book.app_service_plan(region, sku, str(values.get("os_type", "")))
            cost = p.unit_price * HOURS_PER_MONTH * workers
            return Estimate(cost, [f"{workers:g} x {sku} ({p.unit_price:.4f}/h x {HOURS_PER_MONTH} h)"])
        if rtype == "azurerm_linux_virtual_machine":
            size = values.get("size")
            disk = (values.get("os_disk") or [{}])[0]
            if not isinstance(size, str):
                return Estimate(error="VM size only known after apply")
            p = book.linux_vm(region, size)
            cost, lines = p.unit_price * HOURS_PER_MONTH, [f"{size} ({p.unit_price:.4f}/h x {HOURS_PER_MONTH} h)"]
            if isinstance(disk.get("disk_size_gb"), (int, float)) and disk.get("storage_account_type"):
                tier = disk_tier(disk["storage_account_type"], disk["disk_size_gb"])
                d = book.managed_disk(region, tier)
                cost += d.unit_price
                lines.append(f"OS disk {tier} ({d.unit_price:.2f}/month)")
            else:
                lines.append("OS disk size only known after apply, not included")
            return Estimate(cost, lines)
        if rtype == "azurerm_managed_disk":
            size, kind = values.get("disk_size_gb"), values.get("storage_account_type")
            if not isinstance(size, (int, float)) or not isinstance(kind, str):
                return Estimate(error="disk size or type only known after apply")
            tier = disk_tier(kind, size)
            d = book.managed_disk(region, tier)
            return Estimate(d.unit_price, [f"disk {tier} ({d.unit_price:.2f}/month)"])
        if rtype == "azurerm_public_ip":
            if str(values.get("sku", "Standard")).lower() != "standard":
                return Estimate(error="only Standard public IPs are priced (Basic is retired)")
            p = book.public_ip(region)
            return Estimate(p.unit_price * HOURS_PER_MONTH, [f"Standard static IP ({p.unit_price:.4f}/h)"])
    except PriceNotFound as err:
        return Estimate(error=str(err))
    return None


@dataclass
class CostDelta:
    before: float = 0.0
    after: float = 0.0
    items: list[dict] = field(default_factory=list)  # address, before, after, basis
    not_estimated: list[str] = field(default_factory=list)  # usage-based resources that change
    errors: list[str] = field(default_factory=list)

    @property
    def delta(self) -> float:
        return round(self.after - self.before, 2)


def plan_cost(book: PriceBook, changes: list[ResourceChange], usage_based: list[str]) -> CostDelta:
    out = CostDelta()
    for c in changes:
        if not c.is_change:
            continue
        b = estimate(book, c.type, c.before) if c.action in ("update", "replace", "delete") else None
        a = estimate(book, c.type, c.after) if c.action in ("create", "update", "replace") else None
        if b is None and a is None:
            if c.type in usage_based and c.action in ("create", "replace", "delete"):
                out.not_estimated.append(c.address)
            continue
        for est in (b, a):
            if est is not None and est.error:
                out.errors.append(f"{c.address}: {est.error}")
        bm = b.monthly if b and not b.error else 0.0
        am = a.monthly if a and not a.error else 0.0
        if round(am - bm, 2) == 0 and not (b and b.error) and not (a and a.error):
            continue
        out.before += bm
        out.after += am
        basis = "; ".join((a or b).lines) if (a or b) and not (a or b).error else ""
        out.items.append({"address": c.address, "before": round(bm, 2), "after": round(am, 2), "basis": basis})
    out.before, out.after = round(out.before, 2), round(out.after, 2)
    return out
