#!/usr/bin/env python3
"""Review Terraform plan JSON files and write the review as Markdown and JSON.

    python3 scripts/review_plan.py [plan.json ...] [--provider mock] [--out reports/review] [--summary]

With no plan given, reviews the plans listed in config/reviewer.yaml. The
provider is --provider, else $LLM_PROVIDER, else config/reviewer.yaml
(mock). --summary appends the reviews to $GITHUB_STEP_SUMMARY.

Writes <out>/<plan>.md, <out>/<plan>.json and <out>/review.md (all plans,
the PR comment body). Exit 0 when every plan was reviewed, whatever its risk
level: the review informs a person, it does not gate the merge. Exit 2 when
a plan cannot be read.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from reviewer.plan import PlanError  # noqa: E402
from reviewer.providers import ProviderNotConfigured, get_provider  # noqa: E402
from reviewer.render import COMMENT_MARKER, to_dict, to_markdown  # noqa: E402
from reviewer.review import load_settings, review_plan  # noqa: E402
from reviewer.rules import load_rules  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("plans", nargs="*", help="plan JSON files (terraform show -json)")
    ap.add_argument("--provider", help="mock, azure-openai, openai-compatible or anthropic")
    ap.add_argument("--config", default=str(ROOT / "config" / "reviewer.yaml"))
    ap.add_argument("--rules", default=str(ROOT / "config" / "risk-rules.yaml"))
    ap.add_argument("--out", default=os.environ.get("REVIEW_DIR", "reports/review"))
    ap.add_argument("--summary", action="store_true", help="append to $GITHUB_STEP_SUMMARY")
    args = ap.parse_args(argv)

    settings = load_settings(args.config)
    rules = load_rules(args.rules)
    plans = args.plans or [str(ROOT / p) for p in settings.get("plans", [])]
    if not plans:
        print("no plans given and none listed in config/reviewer.yaml", file=sys.stderr)
        return 2
    name = args.provider or os.environ.get("LLM_PROVIDER") or settings.get("provider", "mock")
    provider, provider_error = None, ""
    try:
        provider = get_provider(name, os.environ, settings.get("providers", {}))
    except ProviderNotConfigured as err:
        provider_error = f"provider {name} not configured: {err}"
        print(f"WARNING: {provider_error}; using the rule-based review", file=sys.stderr)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    combined = [COMMENT_MARKER]
    index = []
    for plan in plans:
        try:
            review = review_plan(plan, rules, settings, provider, ROOT, provider_error)
        except PlanError as err:
            print(f"ERROR: {err}", file=sys.stderr)
            return 2
        md = to_markdown(review)
        stem = review.plan.name
        (out / f"{stem}.md").write_text(md, encoding="utf-8")
        (out / f"{stem}.json").write_text(json.dumps(to_dict(review), indent=2) + "\n", encoding="utf-8")
        combined.append(md)
        index.append(
            {"plan": stem, "risk": review.analysis.risk, "mode": review.mode, "facts": len(review.analysis.facts)}
        )
        print(
            f"{stem}: risk {review.analysis.risk.upper()}, {len(review.analysis.facts)} facts, mode {review.mode}"
            + (f" ({review.fallback_reason})" if review.fallback_reason else "")
        )
    body = "\n".join(combined)
    (out / "review.md").write_text(body, encoding="utf-8")
    (out / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    if args.summary and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(body + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
