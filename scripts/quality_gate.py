#!/usr/bin/env python3
"""Final gate for the GitHub Actions workflow.

Reads each job's result from GATE_* environment variables (success,
failure, cancelled, skipped), prints a table to stdout and to
$GITHUB_STEP_SUMMARY, and exits 1 unless every job succeeded.

The gate checks that the analyzer, the guardrails, the eval and the tests
ran and passed. It does not look at the risk level of the reviewed plans:
that is information for the person who approves (docs/adr/0003-...). The
risk levels and eval figures are added below the table when the artifacts
were downloaded.

    GATE_LINT=success GATE_UNIT_TESTS=success ... python3 scripts/quality_gate.py [reports_dir]
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

JOBS = [
    ("GATE_LINT", "Lint", "Ruff, ShellCheck, actionlint, repository checks"),
    ("GATE_UNIT_TESTS", "Unit tests", "plan reading, rules, cost, prompt, providers, guardrails, comment"),
    ("GATE_EVAL", "Evaluation", "fact precision/recall on sample plans, guardrail checks"),
    ("GATE_INFRA", "Infrastructure", "terraform fmt/validate/test, scenarios, TFLint, Checkov"),
    ("GATE_REVIEW", "Plan review", "analyzer and validator ran on the configured plans (stand-in model)"),
]


def _first(reports: Path, *candidates: str) -> Path | None:
    return next((reports / c for c in candidates if (reports / c).is_file()), None)


def main() -> int:
    reports = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("reports")
    rows, failed = [], []
    for env, name, what in JOBS:
        result = os.environ.get(env, "missing")
        ok = result == "success"
        rows.append(f"| {name} | {'PASS' if ok else 'FAIL'} ({result}) | {what} |")
        if not ok:
            failed.append(name)

    lines = [
        f"## Review gate: {'PASSED' if not failed else 'FAILED'}",
        "",
        "| Job | Result | What it checks |",
        "|---|---|---|",
        *rows,
    ]
    index = _first(reports, "reports-review/review/index.json", "review/index.json")
    if index:
        plans = json.loads(index.read_text(encoding="utf-8"))
        listed = ", ".join(f"`{p['plan']}` {p['risk'].upper()} ({p['mode']})" for p in plans)
        lines += ["", f"Reviewed plans (risk is for the approver, not a gate): {listed}."]
    ev = _first(reports, "reports-eval/eval/eval.json", "eval/eval.json")
    if ev:
        t = json.loads(ev.read_text(encoding="utf-8"))["totals"]
        lines += [
            "",
            f"Eval: precision {t['precision']:.2f}, recall {t['recall']:.2f} on {t['plans']} sample plans.",
        ]
    if failed:
        lines += ["", f"Failed: {', '.join(failed)}. Open the job for details."]

    text = "\n".join(lines) + "\n"
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
