# 0004. Every sentence from the model cites fact IDs, and a validator removes what the facts do not back

- Status: accepted
- Date: 2026-12-05

## Context

A summary that is wrong is worse than no summary, because the approver trusts it. Models invent details, round numbers, merge two resources into one, leave out the line that matters, and can be talked into saying "looks good" by text in their input. A prompt that says "do not do this" lowers the rate; it does not stop it.

## Decision

The model answers with one JSON object: lists of items for `summary`, `deleted`, `public`, `cost`, `other` and `questions`, each item `{"text": ..., "facts": ["D1", ...]}`, plus `risk_level`. Temperature is 0 and JSON output is requested where the API supports it. [`reviewer/guardrails.py`](../../reviewer/guardrails.py) then:

1. Rejects the whole answer if it is not JSON in that shape (fallback to the rule-based review).
2. Removes an item that cites no fact, cites an ID that does not exist or was not in the prompt, cites a fact from another section, quotes a number none of its facts contains, names a resource address none of its facts mentions, says the change is approved/safe/risk-free, repeats text aimed at an AI reviewer, contains a link/image/HTML/@mention, is longer than 400 characters, or exceeds the section's item limit. The reason is logged; the removed text is kept in the JSON artifact, never rendered.
3. Adds back, in the rules' own words and marked "added by the guardrail", every fact of the deleted/public/cost sections and every high or medium fact that no kept item covers.
4. Ignores the model's `risk_level`; the review shows the rules' level and notes a disagreement.
5. Falls back to the rule-based review on a provider error, a timeout, or when no item survives.

## Why

- Fact IDs make every sentence checkable by code, so the hallucination check is a set lookup and a substring test, not another model.
- Completeness matters more than style: an approver who misses a deletion because the model skipped it is the failure this project exists to prevent.
- A planted instruction can at most make the model write nonsense that gets removed. It cannot remove a fact, lower the risk level or approve anything. [`scripts/run_eval.py`](../../scripts/run_eval.py) proves this on the `prompt-injection` plan with a stand-in that obeys the planted text.

## Consequences

- Correct paraphrases that use a number the facts do not literally contain ("two storage resources") are removed. The system prompt asks for numbers as given; strict beats clever here.
- The check proves that a sentence is *linked* to a fact, not that it *describes* the fact well. A sentence citing D1 could still understate it; the rule-based fact table under every review is the reference.
- Adding a section or rule means updating the section-to-prefix map and the tests.
