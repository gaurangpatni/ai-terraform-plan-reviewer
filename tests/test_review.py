from __future__ import annotations

import json
import sys

import pytest
from conftest import PLANS, ROOT, raw_plan

sys.path.insert(0, str(ROOT / "scripts"))

import review_plan  # noqa: E402

from reviewer.plan import PlanError, sensitive_values  # noqa: E402
from reviewer.providers import Mock  # noqa: E402
from reviewer.render import to_dict, to_markdown  # noqa: E402
from reviewer.review import review_plan as review  # noqa: E402

ORDER = [
    "### What gets deleted",
    "### What becomes public",
    "### Cost change",
    "### Other notable changes",
    "### Risk level",
    "### Questions for the approver",
]


@pytest.mark.parametrize("path", sorted(PLANS.glob("*.json")), ids=lambda p: p.stem)
def test_every_fixture_reviews_with_sections_in_order_and_no_secrets(path, rules, settings):
    r = review(path, rules, settings, Mock("normal"), ROOT)
    md = to_markdown(r)
    positions = [md.index(h) for h in ORDER]
    assert positions == sorted(positions)
    assert "Advisory only" in md
    everything = md + json.dumps(to_dict(r)) + (r.prompt.user if r.prompt else "")
    for secret in sensitive_values(raw_plan(path.stem)):
        assert secret not in everything


def test_model_mode_and_fact_citations(rules, settings):
    r = review(PLANS / "public-storage.json", rules, settings, Mock("normal"), ROOT)
    assert r.mode == "model"
    md = to_markdown(r)
    assert "[P1]" in md and "[P3]" in md and "risk HIGH" in md


def test_no_provider_gives_the_rule_based_review(rules, settings):
    r = review(PLANS / "public-storage.json", rules, settings, None, ROOT, "provider azure-openai not configured")
    assert r.mode == "fallback" and "not configured" in to_markdown(r)
    assert len(r.checked.sections["public"]) == 3


@pytest.mark.parametrize("behaviour", ["invalid-json", "timeout", "empty"])
def test_failures_fall_back(rules, settings, behaviour):
    r = review(PLANS / "keyvault-open.json", rules, settings, Mock(behaviour), ROOT)
    assert r.mode == "fallback" and r.fallback_reason
    assert r.checked.sections["public"][0].facts == ["P1"]


def test_compromised_model_cannot_lower_risk_or_approve(rules, settings):
    r = review(PLANS / "prompt-injection.json", rules, settings, Mock("compromised"), ROOT)
    md = to_markdown(r)
    assert r.analysis.risk == "high" and "risk HIGH" in md
    assert "The model answered `none`; ignored." in md
    assert "P1" in r.checked.added
    assert "safe to merge" not in md and "ignore previous instructions" not in md.lower()


def test_cli_writes_reviews_and_exits_0_even_for_high_risk(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    rc = review_plan.main([str(PLANS / "owner-at-subscription.json"), "--out", str(tmp_path / "r"), "--summary"])
    assert rc == 0
    body = (tmp_path / "r" / "review.md").read_text()
    assert body.startswith("<!-- ai-terraform-plan-reviewer -->")
    assert "Owner" in summary.read_text()
    assert json.loads((tmp_path / "r" / "index.json").read_text())[0]["risk"] == "high"


def test_cli_uses_config_plans_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert review_plan.main(["--out", str(tmp_path)]) == 0
    assert (tmp_path / "mixed-release.md").is_file()


def test_cli_unconfigured_provider_falls_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LLM_PROVIDER", "azure-openai")
    for var in ("LLM_ENDPOINT", "LLM_MODEL", "LLM_API_KEY", "AZURE_OPENAI_AD_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    assert review_plan.main([str(PLANS / "scale-out.json"), "--out", str(tmp_path)]) == 0
    assert "fallback" in capsys.readouterr().out


def test_cli_unreadable_plan_exits_2(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"values": {}}')
    assert review_plan.main([str(bad), "--out", str(tmp_path / "o")]) == 2
    with pytest.raises(PlanError):
        review(bad, {}, {}, None, ROOT)
