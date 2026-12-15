from __future__ import annotations

import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from reviewer.plan import parse_plan
from reviewer.review import load_settings
from reviewer.rules import analyze, load_rules

ROOT = Path(__file__).resolve().parent.parent
PLANS = ROOT / "examples" / "plans"


@pytest.fixture(scope="session")
def rules() -> dict:
    return load_rules(ROOT / "config" / "risk-rules.yaml")


@pytest.fixture(scope="session")
def settings() -> dict:
    return load_settings(ROOT / "config" / "reviewer.yaml")


def raw_plan(name: str) -> dict:
    return json.loads((PLANS / f"{name}.json").read_text(encoding="utf-8"))


def rc(address: str, actions: list[str], before=None, after=None, **change) -> dict:
    """One resource_changes entry in `terraform show -json` shape."""
    rtype, name = address.split("[")[0].split(".")[-2:]
    return {
        "address": address,
        "mode": "managed",
        "type": rtype,
        "name": name,
        "provider_name": "registry.terraform.io/hashicorp/azurerm",
        "change": {
            "actions": actions,
            "before": before,
            "after": after,
            "after_unknown": change.pop("after_unknown", {}),
            "before_sensitive": change.pop("before_sensitive", {} if before is not None else False),
            "after_sensitive": change.pop("after_sensitive", {} if after is not None else False),
            **change,
        },
    }


def plan_of(*changes: dict) -> dict:
    return {"format_version": "1.2", "terraform_version": "1.17.3", "resource_changes": list(changes)}


@pytest.fixture()
def facts_of(rules):
    """Analyze synthetic resource changes; returns the facts."""

    def run(*changes: dict):
        return analyze(parse_plan(plan_of(*changes), "test"), rules, ROOT).facts

    return run


class Recorder(BaseHTTPRequestHandler):
    """Local HTTP endpoint for provider and GitHub API tests. Behaviour is set
    on the server: `responses` (list of (status, body) popped per request) and
    `delay` (seconds to sleep before answering). Requests are recorded."""

    def _handle(self) -> None:
        import time

        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length).decode() if length else ""
        self.server.requests.append(
            {
                "method": self.command,
                "path": self.path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": body,
            }
        )
        if self.server.delay:
            time.sleep(self.server.delay)
        status, payload = self.server.responses.pop(0) if self.server.responses else (404, {})
        data = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(data)

    do_GET = do_POST = do_PATCH = _handle

    def log_message(self, *args) -> None:
        pass


@pytest.fixture()
def http_server():
    servers = []

    def start(responses=None, delay: float = 0.0):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
        srv.daemon_threads = True
        srv.requests, srv.responses, srv.delay = [], list(responses or []), delay
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        srv.url = f"http://127.0.0.1:{srv.server_address[1]}"
        return srv

    yield start
    for s in servers:
        s.shutdown()
