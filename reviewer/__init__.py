"""AI Terraform plan reviewer.

Deterministic facts first (plan.py, rules.py, cost.py), then an optional
language-model summary that may only restate those facts (prompt.py,
providers.py, guardrails.py), rendered as Markdown for a person who approves
(render.py). review.py ties the steps together.
"""

__version__ = "1.0.0"
