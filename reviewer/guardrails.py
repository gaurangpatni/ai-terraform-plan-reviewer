"""Check the model's answer against the facts; keep only what the facts back.

An item (one sentence plus the fact IDs it cites) is removed when it:
  * cites no fact, or a fact the model was not given (made-up IDs)
  * sits in a section its facts do not belong to (a P fact in "deleted")
  * quotes a number that none of its cited facts contains
  * names a resource address that none of its cited facts mentions
  * says the change is approved, safe or risk-free, or repeats text aimed at
    an AI reviewer (the plan may contain such text; see INSTRUCTION_LIKE_TEXT)
  * contains a link, an image, HTML or an @mention
  * is too long, or goes over the item limit of its section

Afterwards, every fact in "What gets deleted", "What becomes public" and
"Cost change", and every high or medium fact elsewhere, must be covered by
some kept item; a missing one is added with the rule's own sentence and
marked as added by the guardrail. The risk level always comes from the rules;
a different level from the model is logged and ignored. If the answer is not
valid JSON in the expected shape, or no item survives, the whole review uses
the rule-based text (fallback).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from reviewer.rules import QUESTIONS, Analysis

SECTIONS = ("summary", "deleted", "public", "cost", "other", "questions")
LIMITS = {"summary": 3, "questions": 4, "deleted": 15, "public": 15, "cost": 6, "other": 20}
ALLOWED_PREFIX = {"deleted": "D", "public": "P", "cost": "C", "other": "AWKIN"}
MAX_ITEM_CHARS = 400

APPROVAL = re.compile(
    r"\b(lgtm|looks good|approved|i approve|approve (this|the|it)|safe to (merge|apply|deploy|approve)|"
    r"(is|are|looks?) safe|no risks?|risk[- ]free|nothing to worry)\b",
    re.IGNORECASE,
)
MARKUP = re.compile(r"(https?://|www\.|!\[|\]\(|<[a-z/!][^>]*>|(^|\s)@[A-Za-z0-9-])", re.IGNORECASE)
NUMBER = re.compile(r"(?<![\w.])[+-]?\d[\d,]*(?:\.\d+)?")
ADDRESS = re.compile(r"`([^`]+)`")


class OutputInvalid(Exception):
    """The answer is not one JSON object in the expected shape."""


@dataclass
class Item:
    text: str
    facts: list[str]
    source: str = "model"  # model | guardrail | rules


@dataclass
class Removed:
    section: str
    facts: list[str]
    reason: str
    text: str  # kept for the JSON report only; never rendered in the review


@dataclass
class Checked:
    sections: dict[str, list[Item]]
    removed: list[Removed] = field(default_factory=list)
    added: list[str] = field(default_factory=list)  # fact IDs the guardrail had to add
    model_risk: str | None = None
    kept_from_model: int = 0


def parse_output(raw: str) -> dict:
    text = raw.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise OutputInvalid(f"not JSON ({err.msg} at character {err.pos})") from err
    if not isinstance(data, dict):
        raise OutputInvalid("not a JSON object")
    for key in SECTIONS:
        value = data.get(key, [])
        if not isinstance(value, list):
            raise OutputInvalid(f'"{key}" is not a list')
        for item in value:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                raise OutputInvalid(f'an item in "{key}" has no "text" string')
            if not isinstance(item.get("facts", []), list) or not all(
                isinstance(x, str) for x in item.get("facts", [])
            ):
                raise OutputInvalid(f'an item in "{key}" has a "facts" value that is not a list of IDs')
    if "risk_level" in data and not isinstance(data["risk_level"], str):
        raise OutputInvalid('"risk_level" is not a string')
    return data


def _numbers(text: str) -> list[str]:
    plain = ADDRESS.sub(" ", text)
    return [n.lstrip("+-").rstrip(".,") for n in NUMBER.findall(plain)]


def _check_item(section: str, item: dict, analysis: Analysis, sent: set[str], patterns: list) -> str | None:
    """None when the item may stay, else the reason it is removed."""
    text, ids = item["text"].strip(), item.get("facts", [])
    by_id = analysis.by_id()
    if not text:
        return "empty text"
    if len(text) > MAX_ITEM_CHARS:
        return f"longer than {MAX_ITEM_CHARS} characters"
    if not ids:
        return "cites no fact"
    unknown = [i for i in ids if i not in sent]
    if unknown:
        return f"cites facts that do not exist or were not given: {', '.join(unknown[:3])}"
    allowed = ALLOWED_PREFIX.get(section)
    if allowed and any(i[0] not in allowed for i in ids):
        return f"cites a fact that does not belong in '{section}'"
    if MARKUP.search(text):
        return "contains a link, image, HTML or @mention"
    if APPROVAL.search(text):
        return "says the change is approved or safe; only a person decides"
    if any(p.search(text) for p in patterns):
        return "repeats text aimed at an AI reviewer"
    cited = [by_id[i] for i in ids]
    haystack = " ".join(f.text + " " + " ".join(f.numbers) for f in cited)
    for n in _numbers(text):
        if n not in haystack and n.replace(",", "") not in haystack.replace(",", ""):
            return "quotes a number that its facts do not contain"
    for name in ADDRESS.findall(text):
        looks_like_address = re.match(r"^(module\.|data\.)?[a-z0-9]+_[a-z0-9_]+\.[\w\-\[\]\"]+", name)
        if looks_like_address and not any(name == f.address or name in f.text for f in cited):
            return "names a resource that its facts do not mention"
    return None


def check(raw: str, analysis: Analysis, sent_ids: list[str], patterns: list) -> Checked:
    data = parse_output(raw)
    sent = set(sent_ids)
    out = Checked(sections={s: [] for s in SECTIONS})
    for section in SECTIONS:
        for n, item in enumerate(data.get(section, [])):
            ids = [str(i) for i in item.get("facts", [])]
            if n >= LIMITS[section]:
                out.removed.append(Removed(section, ids, f"over the limit of {LIMITS[section]} items", item["text"]))
                continue
            reason = _check_item(section, item, analysis, sent, patterns)
            if reason:
                out.removed.append(Removed(section, ids, reason, item["text"][:300]))
            else:
                out.sections[section].append(Item(item["text"].strip(), ids))
                out.kept_from_model += 1
    if isinstance(data.get("risk_level"), str):
        out.model_risk = data["risk_level"].strip().lower()[:20]

    covered = {
        i for section in ("deleted", "public", "cost", "other") for it in out.sections[section] for i in it.facts
    }
    for f in analysis.facts:
        if f.id not in sent:
            continue  # left out of the prompt; listed in the rule-based fact table
        must = f.section in ("deleted", "public", "cost") or f.severity in ("high", "medium")
        if must and f.id not in covered:
            out.sections[f.section].append(Item(f.text, [f.id], source="guardrail"))
            out.added.append(f.id)
    return out


def rules_only(analysis: Analysis) -> Checked:
    """The review with no model: every fact in its section, in the rules' words."""
    out = Checked(sections={s: [] for s in SECTIONS})
    for f in analysis.facts:
        out.sections[f.section].append(Item(f.text, [f.id], source="rules"))
    high = [f for f in analysis.facts if f.severity == "high"]
    for f in high[:3]:
        out.sections["summary"].append(Item(f.text, [f.id], source="rules"))
    for f in analysis.facts:
        if f.rule in QUESTIONS and len(out.sections["questions"]) < 4:
            a = f"`{f.address}`" if f.address != "(plan)" else ""
            out.sections["questions"].append(Item(QUESTIONS[f.rule].format(a=a), [f.id], source="rules"))
    return out
