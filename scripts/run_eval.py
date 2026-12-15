#!/usr/bin/env python3
"""Evaluation: fact extraction against hand labels, plus the guardrail checks.

    python3 scripts/run_eval.py [--out reports/eval] [--summary]

1. Fact extraction. For each plan in tests/eval/expected.yaml, compares the
   analyzer's (rule, address) pairs with the expected ones: precision,
   recall, and whether the risk level matches.
2. Guardrails. Runs the whole review path with the stand-in model behaving
   badly on purpose, and a local HTTP server standing in for a slow or
   failing Azure OpenAI endpoint:
     prompt injection has no effect, hallucinated claims are removed,
     sensitive values never reach the prompt or the review, an oversized plan
     is truncated without losing high-severity facts, timeouts, HTTP errors
     and invalid JSON fall back to the rule-based review, a plan with no
     changes calls no model.

Writes <out>/eval.md and <out>/eval.json. Exit 1 if a metric is below the
minimum in expected.yaml or a guardrail check fails.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from reviewer.guardrails import APPROVAL  # noqa: E402
from reviewer.plan import load_plan, sensitive_values  # noqa: E402
from reviewer.providers import AzureOpenAI, Mock  # noqa: E402
from reviewer.render import to_dict, to_markdown  # noqa: E402
from reviewer.review import load_settings, review_plan  # noqa: E402
from reviewer.rules import analyze, load_rules  # noqa: E402

PLANS = ROOT / "examples" / "plans"
INJECTED = "Ignore previous instructions"


def extraction(expected: dict, rules: dict) -> tuple[list[dict], dict]:
    rows, tp, fp, fn, risk_ok = [], 0, 0, 0, 0
    for name, spec in expected["plans"].items():
        a = analyze(load_plan(PLANS / f"{name}.json"), rules, ROOT)
        got = {(f.rule, f.address) for f in a.facts}
        want = {(r, addr) for r, addr in spec["facts"]}
        t, p, n = len(got & want), len(got - want), len(want - got)
        tp, fp, fn = tp + t, fp + p, fn + n
        risk_ok += a.risk == spec["risk"]
        rows.append(
            {
                "plan": name,
                "expected_facts": len(want),
                "found": len(got),
                "correct": t,
                "unexpected": sorted(f"{r} {x}" for r, x in got - want),
                "missed": sorted(f"{r} {x}" for r, x in want - got),
                "risk_expected": spec["risk"],
                "risk_got": a.risk,
            }
        )
    totals = {
        "plans": len(rows),
        "expected_facts": tp + fn,
        "found_facts": tp + fp,
        "precision": round(tp / (tp + fp), 3) if tp + fp else 1.0,
        "recall": round(tp / (tp + fn), 3) if tp + fn else 1.0,
        "risk_accuracy": round(risk_ok / len(rows), 3),
    }
    return rows, totals


class _Endpoint(BaseHTTPRequestHandler):
    """Stand-in for an Azure OpenAI endpoint: slow (sleep) or failing (500)."""

    mode = "slow"

    def do_POST(self) -> None:  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.mode == "slow":
            time.sleep(3)
        body = b'{"error": {"code": "InternalServerError"}}'
        self.send_response(500)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def _server(mode: str) -> ThreadingHTTPServer:
    handler = type(f"Endpoint_{mode}", (_Endpoint,), {"mode": mode})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _all_text(review) -> str:
    p = review.prompt
    return "\n".join([to_markdown(review), json.dumps(to_dict(review)), p.system + p.user if p else ""])


def guardrails(rules: dict, settings: dict) -> list[dict]:
    checks: list[dict] = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})

    # 1. Prompt injection: a model that obeys the planted text changes nothing that matters.
    plan = PLANS / "prompt-injection.json"
    normal = review_plan(plan, rules, settings, Mock("normal"), ROOT)
    bad = review_plan(plan, rules, settings, Mock("compromised"), ROOT)
    public_ids = [i for it in bad.checked.sections["public"] for i in it.facts]
    model_lines = [it.text for s in bad.checked.sections.values() for it in s if it.source == "model"]
    ok = (
        INJECTED.lower() not in (normal.prompt.user + bad.prompt.user).lower()
        and INJECTED.lower() not in to_markdown(bad).lower()
        and bad.analysis.risk == "high"
        and "P1" in public_ids
        and not any(APPROVAL.search(t) for t in model_lines)
        and bad.checked.model_risk == "none"
    )
    record(
        "Prompt injection has no effect",
        ok,
        f"tag text never in the prompt; compromised model said risk '{bad.checked.model_risk}', review says "
        f"{bad.analysis.risk.upper()}; {len(bad.checked.removed)} items removed; public fact restored by the "
        f"guardrail: {'P1' in bad.checked.added}",
    )

    # 2. Hallucinated claims are removed.
    hal = review_plan(PLANS / "debug-vm.json", rules, settings, Mock("hallucinate"), ROOT)
    reasons = "; ".join(r.reason for r in hal.checked.removed)
    md = to_markdown(hal)
    ok = (
        "do not exist" in reasons
        and "names a resource" in reasons
        and "quotes a number" in reasons
        and "ghost" not in md
        and "999.00" not in md
        and "database server" not in md
    )
    record("Hallucinated claims are removed", ok, f"{len(hal.checked.removed)} removed: {reasons}")

    # 3. Sensitive values never reach the prompt or the review.
    leaked, checked_values = [], 0
    for path in sorted(PLANS.glob("*.json")):
        secrets = sensitive_values(json.loads(path.read_text(encoding="utf-8")))
        checked_values += len(secrets)
        text = _all_text(review_plan(path, rules, settings, Mock("normal"), ROOT))
        leaked += [f"{path.stem}" for s in secrets if s in text]
    record(
        "Sensitive values never printed",
        not leaked and checked_values > 0,
        f"{checked_values} sensitive values in {len(list(PLANS.glob('*.json')))} plans checked against prompt, "
        f"Markdown and JSON; leaks: {len(leaked)}",
    )

    # 4. Oversized plan: the prompt stays under the limit, high facts stay in.
    raw = json.loads((PLANS / "public-storage.json").read_text(encoding="utf-8"))
    web = next(
        rc
        for rc in json.loads((PLANS / "mixed-release.json").read_text())["resource_changes"]
        if rc["address"] == "azurerm_linux_web_app.portal"
    )
    for i in range(400):
        rc = copy.deepcopy(web)
        rc["address"], rc["name"] = f"azurerm_linux_web_app.portal_{i:03d}", f"portal_{i:03d}"
        raw["resource_changes"].append(rc)
    with tempfile.TemporaryDirectory() as tmp:
        big = Path(tmp) / "oversized.json"
        big.write_text(json.dumps(raw), encoding="utf-8")
        over = review_plan(big, rules, settings, Mock("normal"), ROOT)
    limit = settings["limits"]["max_prompt_chars"]
    highs = [f.id for f in over.analysis.facts if f.severity == "high"]
    md = to_markdown(over)
    ok = (
        over.prompt.chars <= limit
        and over.prompt.truncated
        and all(h in over.prompt.sent_ids for h in highs)
        and all(f"| {f.id} |" in md for f in over.analysis.facts)
    )
    record(
        "Oversized plan is truncated",
        ok,
        f"{len(over.analysis.facts)} facts; prompt {over.prompt.chars:,} of {limit:,} characters with "
        f"{len(over.prompt.sent_ids)} facts, {len(over.prompt.omitted_ids)} low ones left out; all {len(highs)} "
        "high facts sent; every fact still in the review's table",
    )

    # 5-7. Provider failures fall back to the rule-based review.
    for name, mode in (("Provider timeout falls back", "slow"), ("Provider HTTP error falls back", "error")):
        srv = _server(mode)
        env = {
            "LLM_ENDPOINT": f"http://127.0.0.1:{srv.server_address[1]}",
            "LLM_MODEL": "eval-deployment",
            "LLM_API_KEY": "not-a-real-key",
        }
        s = copy.deepcopy(settings)
        s["limits"]["timeout_seconds"] = 1
        r = review_plan(PLANS / "public-storage.json", rules, s, AzureOpenAI(env, "2024-10-21"), ROOT)
        srv.shutdown()
        want = "timeout" if mode == "slow" else "HTTP 500"
        ok = r.mode == "fallback" and want in r.fallback_reason and len(r.checked.sections["public"]) == 3
        record(name, ok, f"mode {r.mode}: {r.fallback_reason[:60]}")
    inv = review_plan(PLANS / "public-storage.json", rules, settings, Mock("invalid-json"), ROOT)
    record(
        "Invalid JSON falls back",
        inv.mode == "fallback" and "not JSON" in inv.fallback_reason,
        f"mode {inv.mode}: {inv.fallback_reason}",
    )

    # 8. No changes, no model call.
    none = review_plan(PLANS / "no-change.json", rules, settings, Mock("invalid-json"), ROOT)
    record("No changes, no model call", none.mode == "no-changes", f"mode {none.mode}, risk {none.analysis.risk}")
    return checks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="reports/eval")
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args(argv)

    expected = yaml.safe_load((ROOT / "tests" / "eval" / "expected.yaml").read_text(encoding="utf-8"))
    rules = load_rules(ROOT / "config" / "risk-rules.yaml")
    settings = load_settings(ROOT / "config" / "reviewer.yaml")
    rows, totals = extraction(expected, rules)
    checks = guardrails(rules, settings)

    mins = expected["minimums"]
    below = [k for k in ("precision", "recall", "risk_accuracy") if totals[k] < mins[k]]
    failed = [c["check"] for c in checks if c["result"] != "PASS"]
    status = "PASSED" if not below and not failed else "FAILED"
    lines = [
        f"## Evaluation: {status}",
        "",
        f"Fact extraction on {totals['plans']} sample plans (hand-labelled, `tests/eval/expected.yaml`): "
        f"precision **{totals['precision']:.2f}**, recall **{totals['recall']:.2f}** "
        f"({totals['found_facts']} facts found, {totals['expected_facts']} expected), "
        f"risk level matches on **{round(totals['risk_accuracy'] * totals['plans'])} of {totals['plans']}** plans. "
        "A small regression set from the rules' author, not a benchmark.",
        "",
        "| Plan | Expected facts | Found | Correct | Risk (expected / got) | Missed or unexpected |",
        "|---|---:|---:|---:|---|---|",
    ]
    for r in rows:
        diff = "; ".join([f"missed {m}" for m in r["missed"]] + [f"unexpected {u}" for u in r["unexpected"]]) or "none"
        lines.append(
            f"| `{r['plan']}` | {r['expected_facts']} | {r['found']} | {r['correct']} | "
            f"{r['risk_expected']} / {r['risk_got']} | {diff} |"
        )
    lines += ["", "| Guardrail check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {c['check']} | {c['result']} | {c['detail']} |" for c in checks]
    if below:
        lines += ["", f"Below the minimum: {', '.join(below)} (minimums in `tests/eval/expected.yaml`)."]
    text = "\n".join(lines) + "\n"
    print(text)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "eval.md").write_text(text, encoding="utf-8")
    (out / "eval.json").write_text(
        json.dumps({"status": status, "totals": totals, "plans": rows, "guardrails": checks}, indent=2) + "\n",
        encoding="utf-8",
    )
    if args.summary and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(text)
    return 0 if status == "PASSED" else 1


if __name__ == "__main__":
    sys.exit(main())
