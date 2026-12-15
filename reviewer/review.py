"""One plan in, one checked review out.

    plan JSON -> facts (rules) -> prompt (facts only) -> model -> checks -> review

Any failure after the facts (provider not configured, HTTP error, timeout,
invalid JSON, nothing left after the checks) gives the rule-based review
instead, with the reason in the guardrail log. A plan that cannot be read is
the only error that stops the program.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from reviewer.guardrails import Checked, OutputInvalid, check, rules_only
from reviewer.plan import Plan, load_plan
from reviewer.prompt import Prompt, build_prompt
from reviewer.providers import Provider, ProviderError
from reviewer.rules import Analysis, analyze


@dataclass
class Review:
    analysis: Analysis
    checked: Checked
    mode: str  # model | fallback | no-changes
    provider: str
    model: str
    prompt: Prompt | None = None
    fallback_reason: str = ""
    seconds: float = 0.0
    raw_output: str = field(default="", repr=False)

    @property
    def plan(self) -> Plan:
        return self.analysis.plan


def load_settings(path: str | Path) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or cfg.get("version") != 1:
        raise ValueError(f"{path}: expected version: 1")
    return cfg


def review_plan(
    plan_path: str | Path, rules: dict, settings: dict, provider: Provider | None, root: Path, provider_error: str = ""
) -> Review:
    analysis = analyze(load_plan(plan_path), rules, root)
    name = provider.name if provider else "none"
    model = provider.model if provider else ""
    if not analysis.plan.changed:
        return Review(analysis, rules_only(analysis), "no-changes", name, model)
    limits = settings.get("limits", {})
    prompt = build_prompt(analysis, limits.get("max_prompt_chars", 12000), limits.get("max_fact_chars", 400))
    if provider is None:
        return Review(analysis, rules_only(analysis), "fallback", name, model, prompt, provider_error)
    started = time.monotonic()
    raw = ""
    try:
        raw = provider.complete(
            prompt.system,
            prompt.user,
            timeout=float(limits.get("timeout_seconds", 30)),
            max_tokens=int(limits.get("max_output_tokens", 1200)),
        )
        checked = check(raw, analysis, prompt.sent_ids, rules["_patterns"])
        if checked.kept_from_model == 0:
            fallback = rules_only(analysis)
            fallback.removed, fallback.model_risk = checked.removed, checked.model_risk
            reason = "no item of the model's answer passed the checks"
            return Review(analysis, fallback, "fallback", name, model, prompt, reason, time.monotonic() - started, raw)
        return Review(analysis, checked, "model", name, model, prompt, "", time.monotonic() - started, raw)
    except (ProviderError, OutputInvalid) as err:
        return Review(
            analysis, rules_only(analysis), "fallback", name, model, prompt, str(err), time.monotonic() - started, raw
        )
