#!/usr/bin/env python3
"""Helpers that let Terraform/OpenTofu produce *real* plan JSON with no Azure
subscription. Used only by scripts/generate-plans.sh, on a laptop; never in CI.

    python3 scripts/plan_fixtures.py stub <workdir>
        Runs two local endpoints until killed:
        * 127.0.0.1:8765, a stand-in for the managed-identity token endpoint.
          It returns an unsigned token with fake claims, so the azurerm
          provider can be configured (ARM_USE_MSI=true, ARM_MSI_ENDPOINT).
        * 127.0.0.1:8766, an HTTP proxy. CONNECT to management.azure.com is
          answered by this process with a self-signed certificate (trusted
          through SSL_CERT_FILE); the provider's start-up calls (cloud
          metadata, resource-provider list) get canned answers. Any other
          request gets 404 and is logged, so nothing can be created or read.

    python3 scripts/plan_fixtures.py state <plan.json> <schema.json> <state.json> [--merge <plan.json>]
        Builds a Terraform state (format version 4) from a plan of the base
        configuration: every resource as the plan would create it, with
        values that are only known after apply (IDs, principal IDs, host
        names, keys) filled with realistic fake values. --merge folds the
        known values of a later plan of the same configuration into the state
        (values derived from other resources' IDs), until a plan against the
        state shows no changes. Planning a changed configuration against that
        state with -refresh=false gives real update, replace and delete
        actions, computed by the azurerm provider itself.

Standard library only (plus the openssl CLI for the stub certificate).
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SUB = "00000000-0000-0000-0000-000000000000"
TENANT = "11111111-1111-1111-1111-111111111111"

# ---------------------------------------------------------------------------
# stub
# ---------------------------------------------------------------------------


def _b64(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


def run_stub(workdir: Path) -> None:
    import ssl

    workdir.mkdir(parents=True, exist_ok=True)
    crt, key = workdir / "stub.crt", workdir / "stub.key"
    if not crt.exists():
        subprocess.run(  # noqa: S603 (fixed arguments)
            [  # noqa: S607 (openssl from PATH)
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                "-keyout", str(key), "-out", str(crt), "-subj", "/CN=management.azure.com",
                "-addext", "subjectAltName=DNS:management.azure.com",
            ],
            check=True,
            capture_output=True,
        )  # fmt: skip
    now = int(time.time())
    claims = {"oid": "33333333-3333-3333-3333-333333333333", "tid": TENANT, "exp": now + 86400, "iat": now}
    token = _b64({"alg": "none", "typ": "JWT"}) + "." + _b64(claims) + ".unsigned"
    log = (workdir / "stub.log").open("a", buffering=1)
    namespaces = [
        "Microsoft.Web", "Microsoft.Storage", "Microsoft.KeyVault", "Microsoft.Network", "Microsoft.Compute",
        "Microsoft.Authorization", "Microsoft.Insights", "Microsoft.OperationalInsights", "Microsoft.Resources",
    ]  # fmt: skip

    class Arm(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send(self, code: int, obj: dict) -> None:
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            log.write(f"{self.command} {self.headers.get('Host')}{self.path}\n")
            path = self.path.split("?")[0].rstrip("/")
            if path.endswith("/metadata/identity/oauth2/token"):
                return self._send(
                    200, {"access_token": token, "expires_in": "86400", "expires_on": str(now + 86400),
                          "resource": "https://management.azure.com/", "token_type": "Bearer"},
                )  # fmt: skip
            if path == f"/subscriptions/{SUB}/providers":
                return self._send(
                    200, {"value": [{"namespace": n, "registrationState": "Registered", "resourceTypes": []}
                                    for n in namespaces]},
                )  # fmt: skip
            return self._send(404, {"error": {"code": "NotInStub", "message": self.path}})

        do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_GET

        def log_message(self, *args) -> None:
            pass

    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(str(crt), str(key))

    class Proxy(BaseHTTPRequestHandler):
        def do_CONNECT(self) -> None:  # noqa: N802
            log.write(f"CONNECT {self.path}\n")
            if not self.path.startswith("management.azure.com:"):
                self.send_error(403, "only management.azure.com is answered by the stub")
                return
            self.send_response(200, "Connection established")
            self.end_headers()
            Arm(ctx.wrap_socket(self.connection, server_side=True), self.client_address, self.server)
            self.close_connection = True

        def log_message(self, *args) -> None:
            pass

    for port, handler in ((8765, Arm), (8766, Proxy)):
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"stub listening on 127.0.0.1:8765 (token) and 127.0.0.1:8766 (proxy); cert {crt}", flush=True)
    while True:
        time.sleep(3600)


# ---------------------------------------------------------------------------
# state
# ---------------------------------------------------------------------------

RG_PATH = {
    "azurerm_virtual_network": "Microsoft.Network/virtualNetworks",
    "azurerm_network_security_group": "Microsoft.Network/networkSecurityGroups",
    "azurerm_public_ip": "Microsoft.Network/publicIPAddresses",
    "azurerm_network_interface": "Microsoft.Network/networkInterfaces",
    "azurerm_linux_virtual_machine": "Microsoft.Compute/virtualMachines",
    "azurerm_managed_disk": "Microsoft.Compute/disks",
    "azurerm_service_plan": "Microsoft.Web/serverFarms",
    "azurerm_linux_web_app": "Microsoft.Web/sites",
    "azurerm_storage_account": "Microsoft.Storage/storageAccounts",
    "azurerm_key_vault": "Microsoft.KeyVault/vaults",
    "azurerm_log_analytics_workspace": "Microsoft.OperationalInsights/workspaces",
}


def _guid(*parts: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join(parts)))


def _fake_id(rtype: str, a: dict, address: str) -> str:
    rg = f"/subscriptions/{SUB}/resourceGroups/{a.get('resource_group_name') or 'rg'}"
    name = a.get("name") or address.split(".")[-1]
    if rtype == "azurerm_resource_group":
        return f"/subscriptions/{SUB}/resourceGroups/{name}"
    if rtype in RG_PATH:
        return f"{rg}/providers/{RG_PATH[rtype]}/{name}"
    if rtype == "azurerm_subnet":
        return f"{rg}/providers/Microsoft.Network/virtualNetworks/{a['virtual_network_name']}/subnets/{name}"
    if rtype == "azurerm_network_security_rule":
        nsg = a["network_security_group_name"]
        return f"{rg}/providers/Microsoft.Network/networkSecurityGroups/{nsg}/securityRules/{name}"
    if rtype == "azurerm_subnet_network_security_group_association":
        return a.get("subnet_id") or f"{rg}/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
    if rtype == "azurerm_network_interface_security_group_association":
        return f"{a.get('network_interface_id')}|{a.get('network_security_group_id')}"
    if rtype == "azurerm_storage_container":
        return f"{a.get('storage_account_id')}/blobServices/default/containers/{name}"
    if rtype == "azurerm_monitor_diagnostic_setting":
        return f"{a.get('target_resource_id')}|{name}"
    if rtype == "azurerm_role_assignment":
        return f"{a.get('scope')}/providers/Microsoft.Authorization/roleAssignments/{_guid(address)}"
    if rtype == "azurerm_key_vault_secret":
        vault = (a.get("key_vault_id") or "/vault").rsplit("/", 1)[-1] or "vault"
        return f"https://{vault}.vault.azure.net/secrets/{name}/{_guid(address).replace('-', '')}"
    return f"{rg}/providers/Unknown/{name}"


def _fill_string(rtype: str, key: str, attrs: dict, address: str, path: str) -> str:
    name = attrs.get("name", "")
    if key == "id":
        return _fake_id(rtype, attrs, address)
    if key == "name" and rtype == "azurerm_role_assignment":
        return _guid(address)
    if key == "tenant_id":
        return TENANT
    if key.endswith(("principal_id", "object_id")) or key in ("guid", "workspace_id", "custom_domain_verification_id"):
        return _guid(address, path)
    if any(s in key for s in ("key", "secret", "password", "connection_string", "token")):
        # Sensitive computed values. Fake, but long and unique, so a test can
        # prove they never reach the review.
        return "FAKE-SENSITIVE-" + hashlib.sha256(f"{address}{path}".encode()).hexdigest()[:24]
    if key == "default_hostname":
        return f"{name}.azurewebsites.net"
    if key == "vault_uri":
        return f"https://{name}.vault.azure.net/"
    if (
        key.startswith("primary_")
        and key.endswith("_endpoint")
        or key.startswith("secondary_")
        and key.endswith("_endpoint")
    ):
        service = key.split("_")[1]
        if service in ("blob", "queue", "table", "file", "dfs", "web"):
            region = "-secondary" if key.startswith("secondary_") else ""
            return f"https://{name}{region}.{service}.core.windows.net/"
        return ""
    if key == "role_definition_id":
        role = _guid(attrs.get("role_definition_name", ""))
        return f"/subscriptions/{SUB}/providers/Microsoft.Authorization/roleDefinitions/{role}"
    if key == "principal_type":
        return "ServicePrincipal"
    if key == "kind" and rtype == "azurerm_service_plan":
        return "linux"
    if key == "access_tier":
        return "Hot"
    if key == "version":
        return _guid(address, "version").replace("-", "")
    return ""


def _attr_type(block: dict, key: str):
    if key in block.get("attributes", {}):
        return ("attr", block["attributes"][key]["type"])
    if key in block.get("block_types", {}):
        return ("block", block["block_types"][key])
    return (None, None)


def _empty_for(type_spec):
    if type_spec == "string":
        return ""
    if type_spec == "number":
        return 0
    if type_spec == "bool":
        return False
    if isinstance(type_spec, list) and type_spec[0] in ("list", "set"):
        return []
    if isinstance(type_spec, list) and type_spec[0] == "map":
        return {}
    return None


def _fill(value, unknown, block: dict, rtype: str, root: dict, address: str, path: str):
    """Fill the parts of `value` that `unknown` marks as unknown."""
    if unknown is True:
        return None  # handled by the caller, which knows the key and type
    if isinstance(unknown, dict) and isinstance(value, dict):
        for key, unk in unknown.items():
            kind, spec = _attr_type(block, key)
            if unk is True:
                if kind == "attr":
                    value[key] = (
                        _fill_string(rtype, key, root, address, f"{path}.{key}")
                        if spec == "string"
                        else _empty_for(spec)
                    )
                elif kind == "block":
                    value[key] = [] if spec["nesting_mode"] in ("list", "set") else None
                continue
            if kind == "block" and isinstance(unk, list) and isinstance(value.get(key), list):
                for i, (v, u) in enumerate(zip(value[key], unk, strict=False)):
                    value[key][i] = _fill(v, u, spec["block"], rtype, root, address, f"{path}.{key}[{i}]")
            elif kind == "attr" and isinstance(unk, list) and isinstance(value.get(key), list):
                value[key] = [
                    ("" if u is True else v) for v, u in zip(value[key], unk + [False] * len(value[key]), strict=False)
                ]
            elif kind == "attr" and isinstance(unk, dict) and isinstance(value.get(key), dict):
                value[key] = {k: ("" if unk.get(k) is True else v) for k, v in value[key].items()}
    return value


def _sensitive_paths(marks, prefix=None) -> list[list[dict]]:
    """after_sensitive marks of a plan -> sensitive_attributes paths of a state."""
    prefix = prefix or []
    if marks is True:
        return [prefix]
    out: list[list[dict]] = []
    if isinstance(marks, dict):
        for k, v in marks.items():
            out += _sensitive_paths(v, [*prefix, {"type": "get_attr", "value": k}])
    elif isinstance(marks, list):
        for i, v in enumerate(marks):
            out += _sensitive_paths(v, [*prefix, {"type": "index", "value": {"value": i, "type": "number"}}])
    return out


def build_state(plan: dict, schema: dict) -> dict:
    provider_key = next(iter(schema["provider_schemas"]))
    rschemas = schema["provider_schemas"][provider_key]["resource_schemas"]
    resources = []
    for rc in plan["resource_changes"]:
        if rc["mode"] != "managed" or rc["change"]["actions"] != ["create"]:
            continue
        rtype = rc["type"]
        attrs = copy.deepcopy(rc["change"]["after"])
        # IDs first, so IDs built from other attributes see known values.
        unknown = rc["change"]["after_unknown"]
        ordered = {"id": unknown["id"]} if "id" in unknown else {}
        ordered.update({k: v for k, v in unknown.items() if k != "id"})
        _fill(attrs, ordered, rschemas[rtype]["block"], rtype, attrs, rc["address"], rc["address"])
        resources.append(
            {
                "mode": "managed",
                "type": rtype,
                "name": rc["name"],
                "provider": rc["provider_name"].join(['provider["', '"]']),
                "instances": [
                    {
                        "schema_version": rschemas[rtype]["version"],
                        "attributes": attrs,
                        "sensitive_attributes": _sensitive_paths(rc["change"].get("after_sensitive")),
                    }
                ],
            }
        )
    return {
        "version": 4,
        "terraform_version": plan.get("terraform_version", "1.9.0"),
        "serial": 1,
        "lineage": _guid("fixture-lineage"),
        "outputs": {},
        "resources": resources,
        "check_results": None,
    }


def merge_plan(state: dict, plan: dict) -> int:
    """Copy known planned values of updated resources into the state. Returns
    the number of resources changed."""
    by_addr = {f"{r['type']}.{r['name']}": r for r in state["resources"]}
    changed = 0
    for rc in plan["resource_changes"]:
        actions = rc["change"]["actions"]
        if actions not in (["update"], ["delete", "create"], ["create", "delete"]) or rc["address"] not in by_addr:
            continue
        inst = by_addr[rc["address"]]["instances"][0]
        after, unknown = rc["change"]["after"], rc["change"]["after_unknown"]
        for key, val in after.items():
            if unknown.get(key) is True:
                continue
            if inst["attributes"].get(key) != val:
                inst["attributes"][key] = val
                changed += 1
        inst["sensitive_attributes"] = _sensitive_paths(rc["change"].get("after_sensitive"))
        # IDs built from attributes that were unknown in the base plan
        # (target resource, scope, parent IDs) are rebuilt from known values.
        inst["attributes"]["id"] = _fake_id(rc["type"], inst["attributes"], rc["address"])
    state["serial"] += 1
    return changed


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "stub":
        run_stub(Path(argv[1]))
        return 0
    if len(argv) >= 4 and argv[0] == "state":
        plan = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        out = Path(argv[3])
        if "--merge" in argv:
            state = json.loads(out.read_text(encoding="utf-8"))
            n = merge_plan(state, json.loads(Path(argv[argv.index("--merge") + 1]).read_text(encoding="utf-8")))
            print(f"merged {n} planned values into {out}")
        else:
            state = build_state(plan, json.loads(Path(argv[2]).read_text(encoding="utf-8")))
            print(f"state with {len(state['resources'])} resources written to {out}")
        out.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
