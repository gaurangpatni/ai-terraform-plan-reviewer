"""Read `terraform show -json` output and hide sensitive values at the door.

Plan JSON carries sensitive values in clear text; only the parallel
`before_sensitive` / `after_sensitive` structures say which ones they are.
`load_plan` replaces every sensitive leaf with SENSITIVE straight away and
keeps only whether it changed, so nothing later in the program (facts,
prompt, review) can print one. The top-level `variables`, `prior_state`,
`configuration` and `planned_values` blocks are never read.

Format reference: https://developer.hashicorp.com/terraform/internals/json-format
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SENSITIVE = "(sensitive value hidden)"
MAX_PLAN_BYTES = 50 * 1024 * 1024


class PlanError(Exception):
    """The file is not a plan this tool can read."""


@dataclass
class ResourceChange:
    address: str
    type: str
    name: str
    mode: str
    action: str  # create, update, replace, delete, no-op, read, forget
    before: Any
    after: Any
    after_unknown: Any
    action_reason: str = ""
    replace_paths: list[list[Any]] = field(default_factory=list)
    sensitive_changes: list[str] = field(default_factory=list)  # attribute paths, values never kept
    importing: bool = False

    @property
    def is_change(self) -> bool:
        return self.action not in ("no-op", "read")

    def get(self, side: str, *path: Any, default: Any = None) -> Any:
        """Value at `path` in before/after; lists of one block are stepped into."""
        node = self.before if side == "before" else self.after
        for step in path:
            if isinstance(node, list) and isinstance(step, str):
                node = node[0] if len(node) == 1 else None
            if isinstance(node, dict):
                node = node.get(step)
            elif isinstance(node, list) and isinstance(step, int) and step < len(node):
                node = node[step]
            else:
                return default
        return default if node is None else node

    def unknown(self, *path: Any) -> bool:
        node = self.after_unknown
        for step in path:
            if node is True:
                return True
            if isinstance(node, list) and isinstance(step, str):
                node = node[0] if len(node) == 1 else None
            if isinstance(node, dict):
                node = node.get(step)
            elif isinstance(node, list) and isinstance(step, int) and step < len(node):
                node = node[step]
            else:
                return False
        return node is True


@dataclass
class Plan:
    name: str
    format_version: str
    terraform_version: str
    changes: list[ResourceChange]
    errored: bool = False

    @property
    def changed(self) -> list[ResourceChange]:
        return [c for c in self.changes if c.is_change]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.changed:
            out[c.action] = out.get(c.action, 0) + 1
        return out


def normalize_actions(actions: list[str]) -> str:
    key = tuple(actions)
    table = {
        ("no-op",): "no-op",
        ("create",): "create",
        ("read",): "read",
        ("update",): "update",
        ("delete",): "delete",
        ("delete", "create"): "replace",
        ("create", "delete"): "replace",
        ("forget",): "forget",
        ("create", "forget"): "replace",
    }
    if key not in table:
        raise PlanError(f"unknown action list {actions!r}")
    return table[key]


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _redact(value: Any, marks: Any) -> Any:
    """Copy of `value` with every leaf that `marks` flags replaced by SENSITIVE."""
    if marks is True:
        return None if value is None else SENSITIVE
    if isinstance(marks, dict) and isinstance(value, dict):
        return {k: _redact(v, marks.get(k)) for k, v in value.items()}
    if isinstance(marks, list) and isinstance(value, list):
        return [_redact(v, marks[i] if i < len(marks) else None) for i, v in enumerate(value)]
    return value


def _sensitive_paths(marks: Any, prefix: str = "") -> list[str]:
    if marks is True:
        return [prefix or "(whole value)"]
    out: list[str] = []
    if isinstance(marks, dict):
        for k, v in marks.items():
            out += _sensitive_paths(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(marks, list):
        for i, v in enumerate(marks):
            out += _sensitive_paths(v, f"{prefix}[{i}]")
    return out


def _at(value: Any, path: str) -> Any:
    node = value
    for part in path.replace("]", "").replace("[", ".").split("."):
        if part == "" or node is None:
            continue
        if isinstance(node, list):
            node = node[int(part)] if part.isdigit() and int(part) < len(node) else None
        elif isinstance(node, dict):
            node = node.get(part)
        else:
            return None
    return node


def _changed_sensitive(before: Any, after: Any, bmarks: Any, amarks: Any, unknown: Any) -> list[str]:
    """Paths of sensitive values that differ between before and after. Compares
    digests and keeps no value."""
    paths = sorted(set(_sensitive_paths(bmarks)) | set(_sensitive_paths(amarks)))
    out = []
    for p in paths:
        if p == "(whole value)":
            continue
        b, a = _at(before, p), _at(after, p)
        if _at(unknown, p) is True or _digest(b) != _digest(a):
            out.append(p)
    return out


def parse_plan(data: dict, name: str = "plan") -> Plan:
    if not isinstance(data, dict) or "format_version" not in data:
        raise PlanError("not Terraform plan JSON (no format_version); use `terraform show -json <planfile>`")
    fmt = str(data["format_version"])
    if not fmt.startswith("1."):
        raise PlanError(f"plan JSON format_version {fmt} is not supported (1.x expected)")
    if "resource_changes" not in data and "planned_values" not in data:
        raise PlanError("this looks like state JSON, not a plan; run `terraform show -json <planfile>`")
    changes = []
    for rc in data.get("resource_changes") or []:
        ch = rc.get("change") or {}
        if not isinstance(ch.get("actions"), list):
            raise PlanError(f"{rc.get('address', '?')}: change.actions missing")
        action = normalize_actions(ch["actions"])
        before, after = ch.get("before"), ch.get("after")
        bmarks, amarks = ch.get("before_sensitive", False), ch.get("after_sensitive", False)
        unknown = ch.get("after_unknown") or {}
        sens = _changed_sensitive(before, after, bmarks, amarks, unknown) if action == "update" else []
        changes.append(
            ResourceChange(
                address=str(rc.get("address", "")),
                type=str(rc.get("type", "")),
                name=str(rc.get("name", "")),
                mode=str(rc.get("mode", "managed")),
                action=action,
                before=_redact(before, bmarks),
                after=_redact(after, amarks),
                after_unknown=unknown,
                action_reason=str(rc.get("action_reason", "")),
                replace_paths=ch.get("replace_paths") or [],
                sensitive_changes=sens,
                importing=bool(ch.get("importing")),
            )
        )
    return Plan(
        name=name,
        format_version=fmt,
        terraform_version=str(data.get("terraform_version", "unknown")),
        changes=[c for c in changes if c.mode == "managed"],
        errored=bool(data.get("errored", False)),
    )


def load_plan(path: str | Path) -> Plan:
    p = Path(path)
    if not p.is_file():
        raise PlanError(f"{p}: file not found")
    if p.stat().st_size > MAX_PLAN_BYTES:
        raise PlanError(f"{p}: larger than {MAX_PLAN_BYTES // 1024 // 1024} MB")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise PlanError(f"{p}: not JSON ({err}); the binary plan file needs `terraform show -json`") from err
    return parse_plan(data, name=p.stem)


def sensitive_values(data: dict) -> list[str]:
    """Every sensitive string in raw plan JSON (for tests and the eval: none of
    them may appear in any output). Includes sensitive input variables."""
    found: list[str] = []

    def walk(value: Any, marks: Any) -> None:
        if marks is True:
            if isinstance(value, str) and value:
                found.append(value)
            elif isinstance(value, (dict, list)):
                walk(value, _all_true(value))
        elif isinstance(marks, dict) and isinstance(value, dict):
            for k, v in value.items():
                walk(v, marks.get(k))
        elif isinstance(marks, list) and isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, marks[i] if i < len(marks) else None)

    for rc in data.get("resource_changes") or []:
        ch = rc.get("change") or {}
        walk(ch.get("before"), ch.get("before_sensitive"))
        walk(ch.get("after"), ch.get("after_sensitive"))
    variables = (data.get("configuration") or {}).get("root_module", {}).get("variables", {})
    for name, spec in variables.items():
        if spec.get("sensitive"):
            v = (data.get("variables") or {}).get(name, {}).get("value")
            if isinstance(v, str) and v:
                found.append(v)
    return sorted(set(found))


def _all_true(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _all_true(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_all_true(v) for v in value]
    return True
