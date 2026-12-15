"""The PR comment script against a local stand-in for the GitHub REST API,
including the very first pull request of a new repository (no comments yet)."""

from __future__ import annotations

import json
import sys

import pytest
from conftest import ROOT

sys.path.insert(0, str(ROOT / "scripts"))

import post_comment  # noqa: E402
import quality_gate  # noqa: E402

MARKER = post_comment.MARKER


@pytest.fixture()
def env(tmp_path, monkeypatch):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 1}}))
    review = tmp_path / "review.md"
    review.write_text(f"{MARKER}\n## Plan review: `mixed-release`, risk HIGH\n")
    summary = tmp_path / "summary.md"
    for k, v in {
        "GITHUB_TOKEN": "ghs_test",
        "GITHUB_REPOSITORY": "gaurangpatni/ai-terraform-plan-reviewer",
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_STEP_SUMMARY": str(summary),
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("PR_NUMBER", raising=False)
    return {"review": str(review), "summary": summary}


def test_first_pull_request_creates_the_comment(env, http_server, monkeypatch):
    srv = http_server([(200, []), (201, {"id": 7})])
    monkeypatch.setenv("GITHUB_API_URL", srv.url)
    assert post_comment.main([env["review"]]) == 0
    get, post = srv.requests
    assert get["method"] == "GET" and get["path"].startswith("/repos/gaurangpatni/ai-terraform-plan-reviewer/issues/1/")
    assert (
        post["method"] == "POST" and post["path"] == "/repos/gaurangpatni/ai-terraform-plan-reviewer/issues/1/comments"
    )
    assert get["headers"]["authorization"] == "Bearer ghs_test"
    assert json.loads(post["body"])["body"].startswith(MARKER)
    assert "posted the review comment" in env["summary"].read_text()


def test_next_push_updates_the_same_comment(env, http_server, monkeypatch):
    existing = [
        {"id": 3, "body": "a human comment", "user": {"type": "User"}},
        {"id": 9, "body": f"{MARKER}\nold review", "user": {"type": "Bot"}},
    ]
    srv = http_server([(200, existing), (200, {"id": 9})])
    monkeypatch.setenv("GITHUB_API_URL", srv.url)
    post_comment.main([env["review"]])
    assert srv.requests[1]["method"] == "PATCH"
    assert srv.requests[1]["path"] == "/repos/gaurangpatni/ai-terraform-plan-reviewer/issues/comments/9"


def test_marker_in_a_human_comment_is_not_overwritten(env, http_server, monkeypatch):
    srv = http_server([(200, [{"id": 3, "body": MARKER, "user": {"type": "User"}}]), (201, {})])
    monkeypatch.setenv("GITHUB_API_URL", srv.url)
    post_comment.main([env["review"]])
    assert srv.requests[1]["method"] == "POST"


@pytest.mark.parametrize(
    "responses",
    [[(403, {"message": "Resource not accessible by integration"})], [(200, []), (403, {"message": "forbidden"})]],
)
def test_refusals_never_fail(env, http_server, monkeypatch, responses):
    srv = http_server(responses)
    monkeypatch.setenv("GITHUB_API_URL", srv.url)
    assert post_comment.main([env["review"]]) == 0
    assert "skipped" in env["summary"].read_text()


def test_no_token_or_not_a_pr_is_skipped(env, monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_TOKEN")
    assert post_comment.main([env["review"]]) == 0
    assert "skipped: not a pull request run" in env["summary"].read_text()


def test_missing_review_file_and_unreachable_api_are_skipped(env, monkeypatch, tmp_path):
    assert post_comment.main([str(tmp_path / "nope.md")]) == 0
    monkeypatch.setenv("GITHUB_API_URL", "http://127.0.0.1:9")
    assert post_comment.main([env["review"]]) == 0
    assert env["summary"].read_text().count("skipped") == 2


def test_long_reviews_are_truncated(env, http_server, monkeypatch, tmp_path):
    big = tmp_path / "big.md"
    big.write_text("x" * 70000)
    srv = http_server([(200, []), (201, {})])
    monkeypatch.setenv("GITHUB_API_URL", srv.url)
    post_comment.main([str(big)])
    body = json.loads(srv.requests[1]["body"])["body"]
    assert len(body) <= post_comment.MAX_BODY and body.startswith(MARKER) and "Truncated" in body


def test_quality_gate_passes_only_when_every_job_succeeded(monkeypatch, tmp_path, capsys):
    for env_name, _, _ in quality_gate.JOBS:
        monkeypatch.setenv(env_name, "success")
    monkeypatch.setattr(sys, "argv", ["quality_gate.py", str(tmp_path)])
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert quality_gate.main() == 0
    monkeypatch.setenv("GATE_EVAL", "failure")
    assert quality_gate.main() == 1
    assert "Failed: Evaluation" in capsys.readouterr().out


def test_quality_gate_shows_risk_without_gating_on_it(monkeypatch, tmp_path, capsys):
    (tmp_path / "review").mkdir()
    (tmp_path / "review" / "index.json").write_text(json.dumps([{"plan": "p", "risk": "high", "mode": "model"}]))
    for env_name, _, _ in quality_gate.JOBS:
        monkeypatch.setenv(env_name, "success")
    monkeypatch.setattr(sys, "argv", ["quality_gate.py", str(tmp_path)])
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert quality_gate.main() == 0
    assert "`p` HIGH (model)" in capsys.readouterr().out
