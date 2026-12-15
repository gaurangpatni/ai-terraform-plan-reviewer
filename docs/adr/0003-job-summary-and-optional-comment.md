# 0003. Job summary for everyone, a PR comment where the token allows it, and a gate that ignores the risk level

- Status: accepted
- Date: 2026-12-05

## Context

Approvers should see the review where they approve: on the pull request. Posting a comment needs `pull-requests: write`. On pull requests from forks, GitHub gives the workflow a read-only token whatever the workflow asks for; the usual workaround, `pull_request_target`, runs with write access next to untrusted code. The review must also never be the reason a merge is blocked or allowed: it is advisory, and a model is involved.

## Decision

- **Analysis is read-only.** The workflow's default is `permissions: contents: read`. The `Plan review (stand-in model)` job writes the review to `$GITHUB_STEP_SUMMARY` and uploads it as the `reports-review` artifact (30 days) on every run.
- **One optional comment job.** `PR comment (same-repository pull requests)` runs only on `pull_request` events whose head repository is this repository. It alone gets `pull-requests: write`; it downloads the review artifact and runs one standard-library script, [`scripts/post_comment.py`](../../scripts/post_comment.py), which creates or updates one comment marked `<!-- ai-terraform-plan-reviewer -->`. It uses the automatic `GITHUB_TOKEN`, so it needs no setup. The script exits 0 on any problem (no token, 403, API error) and says why in the job summary; the job also has `continue-on-error: true`. Fork PRs skip it and read the job summary.
- **The gate does not read the risk level.** `Review gate`, the required check, needs lint, unit tests, eval, infrastructure and the review job. It fails when the analyzer or the guardrails crash, a test or eval check fails, or the IaC checks fail. A HIGH-risk plan passes the gate; the comment job and the optional `live-llm` job are not in its `needs`.

## Why

- Least privilege: one short job holds write access, for one API, and runs no Terraform, no model call and no third-party action.
- Fork-safe without `pull_request_target`.
- If a model or a GitHub API outage could block merges, people would learn to bypass it. If the review could pass a change, it would be an approver, and it must not be one. The person approving reads the facts and decides; branch protection (required reviewers) enforces that, not this workflow.
- The first pull request after the repository is created works: the comment job finds no earlier comment and creates one ([`tests/test_post_comment.py`](../../tests/test_post_comment.py) tests this against a stand-in GitHub API).

## Consequences

- On a same-repository pull request, code changed in that pull request (for example `scripts/post_comment.py` itself) runs with `pull-requests: write`. Only collaborators can push branches to this repository, which is the trust boundary GitHub assumes for the same setting.
- A team that wants HIGH risk to require something (a label, a second reviewer) can add that as branch protection or a separate, deterministic rule; ADR 0001's facts are the input. Not done here, deliberately.
- Organisations that restrict `GITHUB_TOKEN` permissions at the org level may block the comment; the job then reports "skipped" and the review stays in the job summary.
