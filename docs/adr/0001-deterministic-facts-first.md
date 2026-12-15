# 0001. Deterministic facts first; the model only rewords them

- Status: accepted
- Date: 2026-12-05

## Context

The people who approve infrastructure changes (engineering managers, the solution architect) receive a `terraform plan` of several hundred lines. The two things they most need to know are buried in it: what gets deleted (a forced replacement is one line, `-/+`, among many `~`), and what becomes reachable from the internet. A language model can write a readable summary, but it can also miss the one line that matters, invent a resource, or be steered by text inside the plan (tag values, names, app settings are all written by whoever wrote the change).

## Decision

The review is built in two layers.

1. **Rules, no AI** ([`reviewer/plan.py`](../../reviewer/plan.py), [`reviewer/rules.py`](../../reviewer/rules.py), [`reviewer/cost.py`](../../reviewer/cost.py)). Python reads the plan JSON and produces numbered facts: deletes and replacements (with the attribute that forces them, from `replace_paths`), resources that become reachable from any network (storage and Key Vault firewalls, public containers, NSG rules from `*`/`Internet`/`0.0.0.0/0`, database firewall rules, public IPs, public network access), privileged role assignments by scope, weaker transport or protection (HTTPS-only off, lower TLS, shared keys, encryption, purge protection, removed diagnostic settings), changed sensitive values (path only), text addressed to an AI reviewer, and the monthly cost change from a dated price snapshot. Severities and lists (data-bearing types, privileged roles, admin ports, injection patterns, cost thresholds) live in [`config/risk-rules.yaml`](../../config/risk-rules.yaml). The overall risk level is the highest severity among the facts.
2. **Model, optional** ([`reviewer/prompt.py`](../../reviewer/prompt.py)). The model gets the facts, not the plan, and writes plain-English sentences that must cite fact IDs (ADR 0004).

Sensitive values are replaced at load time, using `before_sensitive`/`after_sensitive`, before any other code sees the plan; the plan's `variables`, `prior_state` and `configuration` blocks are never read. Fact text quotes resource addresses and a few enumerated settings (ports, role names, TLS versions), never free-text plan values, so a planted instruction cannot travel from the plan into the prompt.

## Why

- The parts that must be right (did something get deleted, did something open up, how much does it cost) are decided by code that is tested, reviewed and gives the same answer every time.
- The review is useful with no model at all: the rule-based text is the fallback and the CI default path is fully exercised with a stand-in (ADR 0002).
- Severity is a policy decision; it belongs in a reviewed YAML file, not in a prompt.
- Working from plan JSON, not `.tf` files, sees what Terraform will actually do: forced replacements, `count` changes, values only known after apply (never claimed: an unknown value is not a finding).

## Consequences

- A risky change that no rule describes is only listed as "other change" with its changed attribute names. Rules have to grow with the estate; the eval set ([`tests/eval/expected.yaml`](../../tests/eval/expected.yaml)) makes each new rule testable.
- Rules are azurerm-specific. Other providers fall through to "other change" plus generic delete/replace facts.
- The model can make the review easier to read; it cannot make it more complete than the rules.
