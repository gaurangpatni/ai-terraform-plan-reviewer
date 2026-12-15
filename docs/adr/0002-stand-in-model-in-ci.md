# 0002. A deterministic stand-in model and committed plan fixtures in CI

- Status: accepted
- Date: 2026-12-05

## Context

CI must be free, need no secrets, pass on a fork, and give the same result on every run. A real model call needs a key and costs money; its output varies between versions. A real Terraform plan needs Azure credentials. Yet the pipeline should exercise the whole path: plan JSON in, prompt built, model answer parsed, checks applied, Markdown out.

## Decision

- **Plans:** nine plan JSON files in [`examples/plans/`](../../examples/plans/), generated with OpenTofu 1.13.11 and azurerm 4.81.0 from [`infra/`](../../infra/) plus one change each from [`examples/changes/`](../../examples/changes/), against local stand-ins for Azure's sign-in and start-up calls ([`examples/README.md`](../../examples/README.md)). CI validates the base and every change with Terraform 1.17.3, so each fixture traces to code that validates. A unit test checks that every changed address in a fixture is declared in that fixture's own configuration block.
- **Model:** the `mock` provider in [`reviewer/providers.py`](../../reviewer/providers.py) reads the facts out of the prompt and answers with JSON in the requested shape; it is deterministic by construction. It can also misbehave on purpose (`hallucinate`, `compromised`, `invalid-json`, `empty`, `timeout`) so the guardrails are tested against the failures they exist for.
- **Real providers** (`azure-openai`, `openai-compatible`, `anthropic`) run only in the optional `live-llm` job, which starts only when the repository variable `LLM_PROVIDER` is set, and falls back to the rule-based review if the secret is missing.
- Provider adapters are tested against a local HTTP server that records the request (URL, headers, body) and can answer slowly, with an error or with a filtered response.

## Why

- Same commit, same review: a failing test means the code changed, not the model.
- The guardrails are only worth something if they are seen to work; a real model rarely misbehaves on cue.
- Generated fixtures keep the plan JSON shape honest (nested blocks, `after_unknown`, `replace_paths`, `action_reason`, sensitivity marks), which hand-written JSON tends to get wrong.

## Consequences

- CI does not show how a real model words the review. The README says so, and the example review in it is labelled as stand-in output.
- Prompt quality with a real model is checked by hand (runbook part C), not in CI.
- Regenerating fixtures is a local step (`bash scripts/generate-plans.sh`), done when `infra/` or a scenario changes; the pull request template asks for it.
