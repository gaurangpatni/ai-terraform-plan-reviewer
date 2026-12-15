#!/usr/bin/env python3
"""Post the review as one sticky pull request comment. Never fails the job.

    python3 scripts/post_comment.py reports/review/review.md

Uses the workflow's GITHUB_TOKEN (needs pull-requests: write, which the
workflow grants to this job only) and the GitHub REST API:

    GET   /repos/{repo}/issues/{pr}/comments     find our earlier comment (marker)
    PATCH /repos/{repo}/issues/comments/{id}     update it, or
    POST  /repos/{repo}/issues/{pr}/comments     create it

Reads GITHUB_REPOSITORY, GITHUB_EVENT_PATH (for the PR number) and
GITHUB_API_URL (default https://api.github.com). Any problem (no token, fork
PR with a read-only token, API error) is printed as a warning and written to
the job summary; the exit code is always 0, because a missing comment must
not block a merge. The review is in the job summary and the artifact anyway.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

MARKER = "<!-- ai-terraform-plan-reviewer -->"
MAX_BODY = 65000  # GitHub's limit is 65,536 characters


def api(method: str, url: str, token: str, body: dict | None = None) -> tuple[int, object]:
    req = urllib.request.Request(  # noqa: S310 (GITHUB_API_URL, https on GitHub)
        url,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "ai-terraform-plan-reviewer",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", "replace")[:300]


def note(text: str) -> None:
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"\n**Pull request comment:** {text}\n")


def pr_number() -> int | None:
    if os.environ.get("PR_NUMBER", "").isdigit():
        return int(os.environ["PR_NUMBER"])
    path = os.environ.get("GITHUB_EVENT_PATH")
    if path and Path(path).is_file():
        event = json.loads(Path(path).read_text(encoding="utf-8"))
        number = (event.get("pull_request") or {}).get("number")
        return int(number) if number else None
    return None


def post(review_file: str) -> str:
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    base = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    number = pr_number()
    if not token or not repo or not number:
        return "skipped: not a pull request run, or no token"
    path = Path(review_file)
    if not path.is_file():
        return f"skipped: {review_file} not found (did the review job upload it?)"
    body = path.read_text(encoding="utf-8")
    if MARKER not in body:
        body = f"{MARKER}\n{body}"
    if len(body) > MAX_BODY:
        body = body[: MAX_BODY - 200] + "\n\n_Truncated; the full review is in the job summary and artifact._\n"

    status, comments = api("GET", f"{base}/repos/{repo}/issues/{number}/comments?per_page=100", token)
    if status != 200 or not isinstance(comments, list):
        return f"skipped: cannot list comments (HTTP {status}); fork pull requests get a read-only token"
    ours = [c for c in comments if MARKER in (c.get("body") or "") and (c.get("user") or {}).get("type") == "Bot"]
    if ours:
        status, _ = api("PATCH", f"{base}/repos/{repo}/issues/comments/{ours[-1]['id']}", token, {"body": body})
        return "updated the review comment" if status == 200 else f"skipped: update failed (HTTP {status})"
    status, _ = api("POST", f"{base}/repos/{repo}/issues/{number}/comments", token, {"body": body})
    return "posted the review comment" if status == 201 else f"skipped: create failed (HTTP {status})"


def main(argv: list[str]) -> int:
    try:
        note(post(argv[0] if argv else "reports/review/review.md"))
    except Exception as err:  # noqa: BLE001 (a comment must never fail the pipeline)
        note(f"skipped: {type(err).__name__}: {err}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
