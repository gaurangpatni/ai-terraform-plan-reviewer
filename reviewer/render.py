"""Markdown and JSON output of a review.

The Markdown is what an approver reads (job summary, artifact, optional PR
comment). Section order: What gets deleted, What becomes public, Cost change,
Other notable changes, Risk level, Questions for the approver; then the
facts table and the guardrail log, folded.
"""

from __future__ import annotations

from reviewer.guardrails import Item
from reviewer.review import Review
from reviewer.rules import RISK_ORDER

COMMENT_MARKER = "<!-- ai-terraform-plan-reviewer -->"

EMPTY = {
    "deleted": "Nothing is deleted or replaced.",
    "public": "Nothing becomes reachable from the internet.",
    "cost": "No priced resource changes.",
    "other": "No other changes.",
    "questions": "No questions for this plan.",
}
TITLES = {
    "deleted": "What gets deleted",
    "public": "What becomes public",
    "cost": "Cost change",
    "other": "Other notable changes",
}


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _item(it: Item) -> str:
    tag = " (added by the guardrail: the model left this out)" if it.source == "guardrail" else ""
    return f"{it.text} [{', '.join(it.facts)}]{tag}"


def _who(r: Review) -> str:
    if r.mode == "no-changes":
        return "No changes in this plan, so no model was called."
    if r.mode == "fallback":
        return f"Rule-based text: the model step was skipped or failed ({r.fallback_reason})."
    if r.provider == "mock":
        return "Written by the stand-in model (`mock`, used in CI) and checked against the facts."
    return f"Written by `{r.provider}` (`{r.model}`) and checked against the facts."


def to_markdown(r: Review, heading_level: int = 2) -> str:
    a = r.analysis
    h = "#" * heading_level
    sec = r.checked.sections
    counts = ", ".join(f"{n} {k}" for k, n in sorted(a.plan.counts().items())) or "no changes"
    lines = [
        f"{h} Plan review: `{a.plan.name}`, risk {a.risk.upper()}",
        "",
        f"> Advisory only: a person approves or rejects this change; this review cannot. {_who(r)} Plan: {counts}.",
        "",
    ]
    if sec["summary"]:
        lines += ["**In short:** " + " ".join(_item(i) for i in sec["summary"]), ""]
    for key in ("deleted", "public", "cost", "other"):
        lines += [f"{h}# {TITLES[key]}", ""]
        lines += [f"- {_item(i)}" for i in sec[key]] or [EMPTY[key]]
        if key == "cost" and a.cost["items"]:
            lines += [
                "",
                f"| Resource | Before ({a.currency}/month) | After | Basis |",
                "|---|---:|---:|---|",
            ]
            lines += [
                f"| `{i['address']}` | {i['before']:,.2f} | {i['after']:,.2f} | {_cell(i['basis'])} |"
                for i in a.cost["items"]
            ]
            lines += [f"| could not price | | | {_cell(e)} |" for e in a.cost["errors"]]
            lines += ["", f"List prices from `pricing/{a.price_snapshot}`; an estimate of the plan, not a bill."]
        lines.append("")
    by_sev: dict[str, list[str]] = {}
    for f in a.facts:
        by_sev.setdefault(f.severity, []).append(f.id)
    sev_text = "; ".join(f"{s}: {', '.join(by_sev[s])}" for s in ("high", "medium", "low", "info") if s in by_sev)
    lines += [
        f"{h}# Risk level",
        "",
        f"**{a.risk.upper()}**, the highest severity among the facts ({sev_text or 'no facts'}). "
        "Set by the rules in `config/risk-rules.yaml`; the model cannot change it.",
    ]
    if r.checked.model_risk and r.checked.model_risk != a.risk:
        lines.append(f"The model answered `{r.checked.model_risk}`; ignored.")
    lines += ["", f"{h}# Questions for the approver", ""]
    lines += [f"{n}. {_item(i)}" for n, i in enumerate(sec["questions"], 1)] or [EMPTY["questions"]]
    lines += ["", "<details><summary>Facts from the plan and guardrail log</summary>", ""]
    if a.facts:
        lines += ["| ID | Severity | Rule | Fact |", "|---|---|---|---|"]
        lines += [f"| {f.id} | {f.severity} | `{f.rule}` | {_cell(f.text)} |" for f in a.facts]
    else:
        lines.append("No facts: the plan has no changes.")
    lines += ["", *guardrail_log(r), "", "</details>", ""]
    return "\n".join(lines)


def guardrail_log(r: Review) -> list[str]:
    out = [f"- Mode: {r.mode}; provider `{r.provider}`" + (f" (`{r.model}`)" if r.model else "")]
    if r.prompt:
        out.append(
            f"- Prompt: {r.prompt.chars:,} characters, {len(r.prompt.sent_ids)} facts sent"
            + (f", {len(r.prompt.omitted_ids)} left out to fit the limit" if r.prompt.truncated else "")
            + "; plan values, IDs and keys are not sent"
        )
    c = r.checked
    if r.mode == "model" or c.removed:
        out.append(f"- Items kept from the model: {c.kept_from_model}; removed by the checks: {len(c.removed)}")
        for rm in c.removed:
            out.append(f"  - removed from {rm.section} ({', '.join(rm.facts) or 'no facts'}): {rm.reason}")
        if c.added:
            out.append(f"- Facts the model left out, added by the guardrail: {', '.join(c.added)}")
    if r.fallback_reason:
        out.append(f"- Fallback: {r.fallback_reason}")
    out.append("- The risk level and the facts come from the rules, not the model.")
    return out


def to_dict(r: Review) -> dict:
    a = r.analysis
    return {
        "plan": a.plan.name,
        "risk": a.risk,
        "mode": r.mode,
        "provider": r.provider,
        "model": r.model,
        "fallback_reason": r.fallback_reason,
        "counts": a.plan.counts(),
        "facts": [f.to_dict() for f in a.facts],
        "sections": {k: [vars(i) for i in v] for k, v in r.checked.sections.items()},
        "removed": [vars(x) for x in r.checked.removed],
        "added_by_guardrail": r.checked.added,
        "model_risk": r.checked.model_risk,
        "prompt": {
            "chars": r.prompt.chars if r.prompt else 0,
            "sent": r.prompt.sent_ids if r.prompt else [],
            "omitted": r.prompt.omitted_ids if r.prompt else [],
        },
        "cost": a.cost,
        "currency": a.currency,
        "price_snapshot": a.price_snapshot,
        "risk_order": RISK_ORDER,
    }
