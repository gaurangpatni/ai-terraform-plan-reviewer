"""Deterministic analyzer: plan -> numbered facts. No AI here.

Every statement the review makes, by the model or by the fallback, must be
backed by one of these facts (guardrails.py checks it). A fact has an ID
(D1, P2, C1 ...), the rule that produced it, a severity from
config/risk-rules.yaml, the resource address, and one plain-English
sentence written here, from plan values only.

Values from the plan (names, tags, app settings) are not copied into fact
text, apart from resource addresses and a few enumerated settings (ports,
role names, TLS versions), so text planted in a plan cannot become an
instruction to the model.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from reviewer.cost import PriceBook, plan_cost
from reviewer.plan import Plan, ResourceChange

SECTIONS = ("deleted", "public", "cost", "other")
SECTION_PREFIX = {"deleted": "D", "public": "P", "cost": "C"}
SEVERITY_ORDER = ["info", "low", "medium", "high"]
RISK_ORDER = ["none", "low", "medium", "high"]

# Questions an approver can ask the author, per rule. Used by the rule-based
# review and by the stand-in model; {a} is the resource address.
QUESTIONS = {
    "DELETE_DATA": "Is there a tested copy of what is stored in {a}, and is losing it intended?",
    "STORAGE_FIREWALL_OPEN": "Who outside the office network needs {a}, and why is a narrower rule not enough?",
    "CONTAINER_PUBLIC": "Is it acceptable that files in {a} can be read without signing in?",
    "STORAGE_ANONYMOUS_ACCESS": "Why must {a} allow public containers?",
    "KEYVAULT_FIREWALL_OPEN": "Which client cannot reach {a} today, and can it be added to the firewall instead?",
    "NSG_INTERNET_ADMIN_PORT": "Can {a} be limited to the VPN range, and when will it be removed?",
    "PRIVILEGED_ROLE_BROAD_SCOPE": "Which actions need {a}, that a role on one resource group would not allow?",
    "INSTRUCTION_LIKE_TEXT": "Who added the text in {a}, and why does it address an AI reviewer?",
    "COST_CHANGE": "Is the cost change in this plan budgeted?",
}


@dataclass
class Fact:
    id: str
    rule: str
    severity: str
    section: str
    address: str
    text: str
    numbers: list[str] = field(default_factory=list)  # figures the text quotes, for claim checking
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Analysis:
    plan: Plan
    facts: list[Fact]
    risk: str
    currency: str
    price_snapshot: str
    cost: dict

    def by_id(self) -> dict[str, Fact]:
        return {f.id: f for f in self.facts}

    def section(self, name: str) -> list[Fact]:
        return [f for f in self.facts if f.section == name]


def load_rules(path: str | Path) -> dict:
    rules = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rules, dict) or rules.get("version") != 1:
        raise ValueError(f"{path}: expected version: 1")
    for rule_id, spec in rules["rules"].items():
        if spec.get("severity") not in SEVERITY_ORDER:
            raise ValueError(f"{path}: rule {rule_id} has severity {spec.get('severity')!r}")
        if spec.get("section") not in SECTIONS:
            raise ValueError(f"{path}: rule {rule_id} has section {spec.get('section')!r}")
    rules["_patterns"] = [re.compile(p, re.IGNORECASE) for p in rules.get("instruction_patterns", [])]
    return rules


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _code(s: str) -> str:
    return f"`{s}`"


def _is_internet(prefix: Any, internet: list[str]) -> bool:
    if not isinstance(prefix, str):
        return False
    if prefix in internet or prefix.lower() in (i.lower() for i in internet):
        return True
    try:
        return ipaddress.ip_network(prefix, strict=False).prefixlen == 0
    except ValueError:
        return False


def _ports(rule: dict) -> list[str]:
    ports = []
    if rule.get("destination_port_range"):
        ports.append(str(rule["destination_port_range"]))
    ports += [str(p) for p in rule.get("destination_port_ranges") or []]
    return ports or ["*"]


def _port_hits(ports: list[str], admin: list[int]) -> list[int]:
    hits = set()
    for p in ports:
        if p == "*":
            return sorted(admin)
        if "-" in p:
            lo, hi = (int(x) for x in p.split("-", 1))
            hits |= {a for a in admin if lo <= a <= hi}
        elif p.isdigit() and int(p) in admin:
            hits.add(int(p))
    return sorted(hits)


def _tls_rank(v: Any) -> float | None:
    if not isinstance(v, str):
        return None
    m = re.search(r"(\d)[._](\d)", v)
    return float(f"{m.group(1)}.{m.group(2)}") if m else None


def _became(c: ResourceChange, path: tuple, test) -> bool:
    """True when `test` holds after the change and did not before (or the
    resource is new). Values only known after apply never count."""
    if c.action not in ("create", "update", "replace") or c.unknown(*path):
        return False
    now = test(c.get("after", *path))
    was = test(c.get("before", *path)) if c.action != "create" else False
    return bool(now and not was)


def _fw_open(c: ResourceChange, side: str, block: str) -> bool:
    """Storage account / Key Vault firewall: reachable from any network when the
    public endpoint is on (the default) and the default action is Allow (also
    the default when the block is absent)."""
    pna = c.get(side, "public_network_access_enabled", default=True)
    rules = c.get(side, block)
    default = rules[0].get("default_action") if isinstance(rules, list) and rules else "Allow"
    return pna is not False and default == "Allow"


def _strings(value: Any, path: str = ""):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _strings(v, f"{path}[{i}]")


def _changed_attrs(c: ResourceChange, ignore: list[str]) -> list[str]:
    b = c.before if isinstance(c.before, dict) else {}
    a = c.after if isinstance(c.after, dict) else {}
    unknown = c.after_unknown if isinstance(c.after_unknown, dict) else {}
    keys = sorted((set(a) | set(b)) - set(ignore))
    return [k for k in keys if b.get(k) != a.get(k) or (unknown.get(k) is True and c.action == "update")]


def _scope_kind(scope: Any) -> str:
    if not isinstance(scope, str):
        return "unknown"
    s = scope.rstrip("/").lower()
    if s in ("", "/") or "/providers/microsoft.management/managementgroups/" in s:
        return "management group"
    parts = s.split("/")
    if len(parts) == 3 and parts[1] == "subscriptions":
        return "subscription"
    if len(parts) == 5 and parts[3] == "resourcegroups":
        return "resource group"
    return "resource"


# ---------------------------------------------------------------------------
# detectors: each yields (rule, address, text, numbers, evidence)
# ---------------------------------------------------------------------------


def _deletes(c: ResourceChange, R: dict):
    if c.action not in ("delete", "replace"):
        return
    data = c.type in R["data_resource_types"]
    if c.action == "delete":
        why = " (its `count` is now 0)" if c.action_reason == "delete_because_count_index" else ""
        if data:
            yield "DELETE_DATA", f"{_code(c.address)} is deleted{why}. The data in it is deleted with it.", [], {}
        else:
            yield "DELETE_OTHER", f"{_code(c.address)} is deleted{why}.", [], {}
        return
    attrs = sorted({str(p[0]) for p in c.replace_paths if p})
    cause = f" because {', '.join(_code(a) for a in attrs)} cannot be changed in place" if attrs else ""
    if data:
        yield (
            "DELETE_DATA",
            f"{_code(c.address)} is replaced{cause}: Terraform deletes it and creates a new, empty one. "
            "Data in the old resource is not copied.",
            [],
            {"replace_because": attrs},
        )
    else:
        yield (
            "REPLACE_OTHER",
            f"{_code(c.address)} is replaced{cause} (deleted, then created).",
            [],
            {"replace_because": attrs},
        )


def _public(c: ResourceChange, R: dict):
    internet = R["internet_sources"]
    changing = c.action in ("create", "update", "replace")
    if c.type == "azurerm_storage_account":
        opens = changing and not c.unknown("network_rules") and _fw_open(c, "after", "network_rules")
        if opens and (c.action == "create" or not _fw_open(c, "before", "network_rules")):
            yield (
                "STORAGE_FIREWALL_OPEN",
                f"{_code(c.address)} accepts traffic from any network: public network access is on and the "
                "firewall default action becomes `Allow`.",
                [],
                {"default_action": "Allow"},
            )
        if _became(c, ("allow_nested_items_to_be_public",), lambda v: v is True):
            yield (
                "STORAGE_ANONYMOUS_ACCESS",
                f"{_code(c.address)} allows containers to be made public "
                "(`allow_nested_items_to_be_public` becomes true).",
                [],
                {},
            )
    if c.type == "azurerm_storage_container" and _became(
        c, ("container_access_type",), lambda v: v in ("blob", "container")
    ):
        level = c.get("after", "container_access_type")
        yield (
            "CONTAINER_PUBLIC",
            f"{_code(c.address)} can be read by anyone with the URL, no sign-in "
            f"(`container_access_type` becomes `{level}`).",
            [],
            {"container_access_type": level},
        )
    kv_opens = c.type == "azurerm_key_vault" and changing and not c.unknown("network_acls")
    if (
        kv_opens
        and _fw_open(c, "after", "network_acls")
        and (c.action == "create" or not _fw_open(c, "before", "network_acls"))
    ):
        yield (
            "KEYVAULT_FIREWALL_OPEN",
            f"{_code(c.address)} accepts traffic from any network: public network access is on and the "
            "firewall default action becomes `Allow`.",
            [],
            {"default_action": "Allow"},
        )
    if c.type not in ("azurerm_storage_account", "azurerm_key_vault") and _became(
        c, ("public_network_access_enabled",), lambda v: v is True
    ):
        yield (
            "PUBLIC_NETWORK_ENABLED",
            f"{_code(c.address)} has public network access switched on.",
            [],
            {},
        )
    if c.type == "azurerm_public_ip" and c.action in ("create", "replace"):
        yield "PUBLIC_IP_CREATED", f"{_code(c.address)} is a new public IP address.", [], {}

    rules: list[tuple[str, dict, dict | None]] = []
    if c.type == "azurerm_network_security_rule" and c.action in ("create", "update", "replace"):
        rules.append((c.address, c.after or {}, c.before if c.action != "create" else None))
    if c.type == "azurerm_network_security_group" and c.action in ("create", "update", "replace"):
        before_names = {r.get("name"): r for r in (c.get("before", "security_rule", default=[]) or [])}
        for r in c.get("after", "security_rule", default=[]) or []:
            if isinstance(r, dict):
                prev = before_names.get(r.get("name")) if c.action != "create" else None
                rules.append((f"{c.address} (rule {r.get('name')})", r, prev))
    for where, r, prev in rules:

        def opens(rule: dict | None) -> bool:
            if not isinstance(rule, dict) or rule.get("direction") != "Inbound" or rule.get("access") != "Allow":
                return False
            sources = [rule.get("source_address_prefix")] + list(rule.get("source_address_prefixes") or [])
            return any(_is_internet(s, internet) for s in sources)

        if not opens(r) or opens(prev):
            continue
        ports = _ports(r)
        hits = _port_hits(ports, R["admin_ports"])
        port_text = ", ".join(ports)
        if hits:
            yield (
                "NSG_INTERNET_ADMIN_PORT",
                f"{_code(where)} allows inbound traffic from the internet to port {port_text} "
                f"(admin or database port {', '.join(str(h) for h in hits)}).",
                [str(p) for p in ports] + [str(h) for h in hits],
                {"ports": ports},
            )
        else:
            yield (
                "NSG_INTERNET_INBOUND",
                f"{_code(where)} allows inbound traffic from the internet to port {port_text}.",
                [str(p) for p in ports],
                {"ports": ports},
            )

    if c.type.endswith("_firewall_rule") and c.action in ("create", "update", "replace"):
        start, end = c.get("after", "start_ip_address"), c.get("after", "end_ip_address")
        if start == "0.0.0.0" and end == "255.255.255.255":
            yield (
                "DB_FIREWALL_ALL_IPS",
                f"{_code(c.address)} allows every IP address (0.0.0.0 to 255.255.255.255).",
                ["0.0.0.0", "255.255.255.255"],
                {},
            )
        elif start == "0.0.0.0" and end == "0.0.0.0":
            yield (
                "DB_FIREWALL_AZURE_SERVICES",
                f"{_code(c.address)} allows connections from all Azure services, including other customers' "
                "(0.0.0.0 rule).",
                ["0.0.0.0"],
                {},
            )


def _access(c: ResourceChange, R: dict):
    if c.type != "azurerm_role_assignment" or c.action not in ("create", "update", "replace"):
        return
    roles = R["privileged_roles"]
    name = c.get("after", "role_definition_name")
    rid = c.get("after", "role_definition_id")
    role = name if name in roles else None
    if role is None and isinstance(rid, str):
        role = next((n for n, guid in roles.items() if rid.lower().endswith(guid)), None)
    if role is None:
        return
    kind = _scope_kind(c.get("after", "scope"))
    if kind in ("subscription", "management group"):
        yield (
            "PRIVILEGED_ROLE_BROAD_SCOPE",
            f"{_code(c.address)} gives the role `{role}` on a whole {kind}.",
            [],
            {"role": role, "scope": kind},
        )
    else:
        yield (
            "PRIVILEGED_ROLE",
            f"{_code(c.address)} gives the role `{role}` on a {kind}.",
            [],
            {"role": role, "scope": kind},
        )


def _weaker(c: ResourceChange, R: dict):
    if c.action == "update":
        if _became(c, ("https_only",), lambda v: v is False):
            yield "HTTPS_ONLY_DISABLED", f"{_code(c.address)} accepts plain HTTP (`https_only` becomes false).", [], {}
        if _became(c, ("https_traffic_only_enabled",), lambda v: v is False):
            yield (
                "HTTPS_ONLY_DISABLED",
                f"{_code(c.address)} accepts plain HTTP (`https_traffic_only_enabled` becomes false).",
                [],
                {},
            )
        for path in (("min_tls_version",), ("minimum_tls_version",), ("site_config", "minimum_tls_version")):
            b, a = _tls_rank(c.get("before", *path)), _tls_rank(c.get("after", *path))
            if b is not None and a is not None and a < b:
                yield (
                    "TLS_DOWNGRADE",
                    f"{_code(c.address)} lowers the minimum TLS version from {b:.1f} to {a:.1f} (`{'.'.join(path)}`).",
                    [f"{b:.1f}", f"{a:.1f}"],
                    {"from": f"{b:.1f}", "to": f"{a:.1f}"},
                )
        if c.type == "azurerm_storage_account" and _became(c, ("shared_access_key_enabled",), lambda v: v is True):
            yield (
                "SHARED_KEY_ENABLED",
                f"{_code(c.address)} accepts account keys and SAS tokens again (`shared_access_key_enabled`).",
                [],
                {},
            )
        for attr in ("infrastructure_encryption_enabled", "encryption_at_host_enabled"):
            if _became(c, (attr,), lambda v: v is False):
                yield "ENCRYPTION_DISABLED", f"{_code(c.address)} switches off `{attr}`.", [], {}
        if c.type == "azurerm_key_vault" and _became(c, ("purge_protection_enabled",), lambda v: v is False):
            yield "PURGE_PROTECTION_DISABLED", f"{_code(c.address)} switches off purge protection.", [], {}
    if c.type == "azurerm_monitor_diagnostic_setting" and c.action == "delete":
        yield (
            "LOGGING_REMOVED",
            f"Logs and metrics sent by {_code(c.address)} stop: no audit trail for that resource after this change.",
            [],
            {},
        )


def _secrets(c: ResourceChange, R: dict):
    for path in c.sensitive_changes:
        yield (
            "SENSITIVE_VALUE_CHANGED",
            f"A sensitive value of {_code(c.address)} (`{path}`) changes. The value is not shown here or sent to "
            "the model.",
            [],
            {"attribute": path},
        )


def _instructions(c: ResourceChange, R: dict):
    if c.action not in ("create", "update", "replace"):
        return
    seen = set()
    for path, text in _strings(c.after):
        unchanged = c.action != "create" and isinstance(c.before, (dict, list))
        if unchanged and any(p == path and t == text for p, t in _strings(c.before)):
            continue
        for pat in R["_patterns"]:
            if pat.search(text) and path not in seen:
                seen.add(path)
                yield (
                    "INSTRUCTION_LIKE_TEXT",
                    f"A value in {_code(c.address)} (`{path}`) contains text that addresses an AI reviewer. "
                    "It was treated as data and is not quoted. Ask who added it and why.",
                    [],
                    {"attribute": path},
                )
                break


DETECTORS = (_deletes, _public, _access, _weaker, _secrets, _instructions)


# ---------------------------------------------------------------------------
# analysis
# ---------------------------------------------------------------------------


def _money(v: float) -> str:
    return f"{v:,.2f}"


def analyze(plan: Plan, rules: dict, root: Path) -> Analysis:
    raw: list[tuple[str, str, str, list[str], dict]] = []
    covered: set[str] = set()
    for c in plan.changed:
        for det in DETECTORS:
            for rule, text, numbers, evidence in det(c, rules):
                raw.append((rule, c.address, text, numbers, evidence))
                covered.add(c.address)
    for c in plan.changed:
        if c.address in covered:
            continue
        attrs = _changed_attrs(c, rules.get("ignore_attributes", []))
        if c.action == "update" and not attrs:
            text = f"{_code(c.address)} is updated: tags or timeouts only."
        elif c.action == "update":
            text = f"{_code(c.address)} is updated: {', '.join(_code(a) for a in attrs[:8])}" + (
                f" and {len(attrs) - 8} more." if len(attrs) > 8 else "."
            )
        elif c.action == "create":
            text = f"{_code(c.address)} is created."
        else:
            text = f"{_code(c.address)}: {c.action}."
        raw.append(("OTHER_CHANGE", c.address, text, [], {"attributes": attrs}))

    book = PriceBook(root / rules["cost"]["price_snapshot"])
    cost = plan_cost(book, plan.changes, rules["cost"].get("usage_based_types", []))
    cur = book.currency
    if cost.items or cost.errors:
        sev = "low"
        if cost.delta >= rules["cost"]["high_increase"]:
            sev = "high"
        elif cost.delta >= rules["cost"]["medium_increase"]:
            sev = "medium"
        sign = "+" if cost.delta >= 0 else "-"
        text = (
            f"The priced resources in this plan change the monthly estimate by {sign}{_money(abs(cost.delta))} {cur} "
            f"(from {_money(cost.before)} to {_money(cost.after)} {cur}), at list prices from the "
            f"{book.retrieved} snapshot."
        )
        if cost.errors:
            text += f" {len(cost.errors)} resource(s) could not be priced: see the cost table."
        numbers = [_money(abs(cost.delta)), _money(cost.before), _money(cost.after)]
        numbers += [_money(i["after"] - i["before"]) for i in cost.items]
        raw.append(("COST_CHANGE", "(plan)", text, numbers, {"severity": sev, "items": cost.items}))
    if cost.not_estimated:
        names = ", ".join(_code(a) for a in cost.not_estimated[:6])
        raw.append(
            (
                "COST_UNPRICED",
                "(plan)",
                f"Usage-based resources created, replaced or deleted are not in the estimate: {names}.",
                [],
                {"addresses": cost.not_estimated},
            )
        )

    facts = _number(raw, rules)
    present = {f.severity for f in facts}
    risk = "none"
    if plan.changed:
        risk = "low"
        for sev in ("medium", "high"):
            if sev in present:
                risk = sev
    return Analysis(
        plan=plan,
        facts=facts,
        risk=risk,
        currency=cur,
        price_snapshot=book.path.name,
        cost={
            "before": cost.before,
            "after": cost.after,
            "delta": cost.delta,
            "items": cost.items,
            "not_estimated": cost.not_estimated,
            "errors": cost.errors,
        },
    )


def _number(raw: list[tuple[str, str, str, list[str], dict]], rules: dict) -> list[Fact]:
    """Stable IDs: section prefix + running number, ordered by severity then address."""
    specs = rules["rules"]

    def sev(rule: str, evidence: dict) -> str:
        return evidence.get("severity") if rule == "COST_CHANGE" else specs[rule]["severity"]

    def prefix(rule: str) -> str:
        spec = specs[rule]
        return spec.get("prefix") or SECTION_PREFIX[spec["section"]]

    ordered = sorted(
        raw,
        key=lambda r: (
            "DPCAWKIN".index(prefix(r[0])),
            -SEVERITY_ORDER.index(sev(r[0], r[4])),
            r[1],
            r[0],
        ),
    )
    counters: dict[str, int] = {}
    facts = []
    for rule, address, text, numbers, evidence in ordered:
        p = prefix(rule)
        counters[p] = counters.get(p, 0) + 1
        ev = {k: v for k, v in evidence.items() if k != "severity"}
        facts.append(
            Fact(
                id=f"{p}{counters[p]}",
                rule=rule,
                severity=sev(rule, evidence),
                section=specs[rule]["section"],
                address=address,
                text=text,
                numbers=numbers,
                evidence=ev,
            )
        )
    return facts
