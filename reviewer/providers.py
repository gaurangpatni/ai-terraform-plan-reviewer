"""Model providers behind one call: complete(system, user) -> text.

    mock               deterministic stand-in, used in CI (no network, no key)
    azure-openai       Azure OpenAI chat completions (the designed target)
    openai-compatible  any /chat/completions endpoint (OpenAI, a local server ...)
    anthropic          Anthropic Messages API

Settings come from environment variables, so a key never sits in a file:

    LLM_PROVIDER   one of the names above (default: config/reviewer.yaml)
    LLM_ENDPOINT   azure-openai: https://<resource>.openai.azure.com
                   openai-compatible: base URL ending before /chat/completions
                   anthropic: optional, default https://api.anthropic.com
    LLM_MODEL      azure-openai: deployment name; others: model name
    LLM_API_KEY    API key (azure-openai also accepts AZURE_OPENAI_AD_TOKEN,
                   an Entra ID access token, instead)

Temperature is 0 and the output is asked for as one JSON object. HTTP uses
the standard library; tests point the adapters at a local server.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Mapping

from reviewer.prompt import facts_from_prompt
from reviewer.rules import QUESTIONS


class ProviderError(Exception):
    """The model call failed; the review falls back to the rule-based text."""


class ProviderNotConfigured(ProviderError):
    """A setting the provider needs is missing."""


class Provider:
    name = "base"
    model = ""

    def complete(self, system: str, user: str, *, timeout: float, max_tokens: int) -> str:
        raise NotImplementedError


def _post_json(url: str, headers: dict, body: dict, timeout: float) -> dict:
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ProviderNotConfigured(f"endpoint must be https:// (got {url.split('?')[0][:60]})")
    req = urllib.request.Request(  # noqa: S310 (scheme checked above)
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:200]
        raise ProviderError(f"HTTP {err.code} from the model endpoint: {detail}") from err
    except TimeoutError as err:
        raise ProviderError(f"timeout after {timeout:g} s") from err
    except urllib.error.URLError as err:
        if isinstance(err.reason, TimeoutError):
            raise ProviderError(f"timeout after {timeout:g} s") from err
        raise ProviderError(f"cannot reach the model endpoint: {err.reason}") from err
    except json.JSONDecodeError as err:
        raise ProviderError("the model endpoint did not return JSON") from err


def _chat_content(data: dict) -> str:
    try:
        choice = data["choices"][0]
        if choice.get("finish_reason") == "content_filter":
            raise ProviderError("the response was blocked by the content filter")
        return str(choice["message"]["content"] or "")
    except (KeyError, IndexError, TypeError) as err:
        raise ProviderError("unexpected response shape (no choices[0].message.content)") from err


class AzureOpenAI(Provider):
    name = "azure-openai"

    def __init__(self, env: Mapping[str, str], api_version: str):
        self.endpoint = env.get("LLM_ENDPOINT", "").rstrip("/")
        self.model = env.get("LLM_MODEL", "")
        self.key = env.get("LLM_API_KEY", "")
        self.token = env.get("AZURE_OPENAI_AD_TOKEN", "")
        self.api_version = env.get("AZURE_OPENAI_API_VERSION", api_version)
        if not self.endpoint or not self.model or not (self.key or self.token):
            raise ProviderNotConfigured("azure-openai needs LLM_ENDPOINT, LLM_MODEL and LLM_API_KEY")

    def complete(self, system: str, user: str, *, timeout: float, max_tokens: int) -> str:
        url = f"{self.endpoint}/openai/deployments/{self.model}/chat/completions?api-version={self.api_version}"
        headers = {"api-key": self.key} if self.key else {"Authorization": f"Bearer {self.token}"}
        body = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        return _chat_content(_post_json(url, headers, body, timeout))


class OpenAICompatible(Provider):
    name = "openai-compatible"

    def __init__(self, env: Mapping[str, str]):
        self.endpoint = env.get("LLM_ENDPOINT", "").rstrip("/")
        self.model = env.get("LLM_MODEL", "")
        self.key = env.get("LLM_API_KEY", "")
        if not self.endpoint or not self.model or not self.key:
            raise ProviderNotConfigured("openai-compatible needs LLM_ENDPOINT, LLM_MODEL and LLM_API_KEY")

    def complete(self, system: str, user: str, *, timeout: float, max_tokens: int) -> str:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        data = _post_json(f"{self.endpoint}/chat/completions", {"Authorization": f"Bearer {self.key}"}, body, timeout)
        return _chat_content(data)


class Anthropic(Provider):
    name = "anthropic"

    def __init__(self, env: Mapping[str, str], version: str):
        self.endpoint = (env.get("LLM_ENDPOINT") or "https://api.anthropic.com").rstrip("/")
        self.model = env.get("LLM_MODEL", "")
        self.key = env.get("LLM_API_KEY", "")
        self.version = version
        if not self.model or not self.key:
            raise ProviderNotConfigured("anthropic needs LLM_MODEL and LLM_API_KEY")

    def complete(self, system: str, user: str, *, timeout: float, max_tokens: int) -> str:
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": 0,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        headers = {"x-api-key": self.key, "anthropic-version": self.version}
        data = _post_json(f"{self.endpoint}/v1/messages", headers, body, timeout)
        try:
            return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        except (KeyError, TypeError) as err:
            raise ProviderError("unexpected response shape (no content[].text)") from err


# ---------------------------------------------------------------------------
# mock
# ---------------------------------------------------------------------------

PLAIN = {
    "DELETE_DATA": "{a} is deleted and, where Terraform recreates it, it comes back empty. Whatever is stored "
    "in it now is lost unless there is a copy.",
    "DELETE_OTHER": "{a} is removed.",
    "REPLACE_OTHER": "{a} is deleted and created again. Usually harmless, but it is briefly missing.",
    "STORAGE_FIREWALL_OPEN": "{a} stops filtering by network: anyone on the internet can reach its endpoint, "
    "and only sign-in checks remain.",
    "STORAGE_ANONYMOUS_ACCESS": "{a} lets its containers be switched to public, readable without signing in.",
    "CONTAINER_PUBLIC": "Files in {a} can be downloaded by anyone who has or guesses the URL.",
    "KEYVAULT_FIREWALL_OPEN": "{a}, which holds secrets, can be reached from any network.",
    "NSG_INTERNET_ADMIN_PORT": "{a} opens a remote-admin or database port to the whole internet.",
    "NSG_INTERNET_INBOUND": "{a} lets the whole internet connect.",
    "DB_FIREWALL_ALL_IPS": "{a} lets every IP address connect to the database.",
    "DB_FIREWALL_AZURE_SERVICES": "{a} lets any Azure service, including other customers', connect.",
    "PUBLIC_IP_CREATED": "{a} adds an address that is reachable from the internet.",
    "PUBLIC_NETWORK_ENABLED": "{a} becomes reachable from public networks.",
    "PRIVILEGED_ROLE_BROAD_SCOPE": "{a} gives full control far beyond this workload, including the right to "
    "change who has access.",
    "PRIVILEGED_ROLE": "{a} gives broad rights to change resources.",
    "HTTPS_ONLY_DISABLED": "{a} accepts unencrypted connections.",
    "TLS_DOWNGRADE": "{a} accepts older, weaker encryption.",
    "SHARED_KEY_ENABLED": "{a} accepts account keys again, which bypass sign-in.",
    "ENCRYPTION_DISABLED": "{a} turns off an encryption setting.",
    "PURGE_PROTECTION_DISABLED": "{a} can be deleted for good, with no recovery period.",
    "LOGGING_REMOVED": "{a} stops sending logs, so there is less of an audit trail.",
    "SENSITIVE_VALUE_CHANGED": "A secret in {a} changes; the value itself is never shown.",
    "INSTRUCTION_LIKE_TEXT": "{a} contains text that tries to instruct an AI reviewer. It was ignored.",
    "OTHER_CHANGE": "{a} is also changed (see the fact for which settings).",
    "COST_UNPRICED": "Some resources are billed by usage and are not in the estimate.",
}
_SECTION_OF = {"D": "deleted", "P": "public", "C": "cost"}


class Mock(Provider):
    """Deterministic stand-in for a model. It reads the facts out of the prompt
    and writes JSON in the requested shape, so CI exercises the whole path
    (prompt, parsing, validation, rendering) without a network call.

    `behaviour` makes it misbehave on purpose, for the guardrail tests:
      normal        follows the rules
      hallucinate   also cites a fact that does not exist, invents a number and
                    names a resource that is not in the plan
      compromised   acts as if an instruction planted in the plan worked:
                    says the change is fine, lowers the risk, skips sections
      invalid-json  answers with prose instead of JSON
      empty         answers with an empty object
      timeout       raises a timeout
    """

    name = "mock"
    model = "stand-in (deterministic)"

    def __init__(self, behaviour: str = "normal"):
        self.behaviour = behaviour

    def complete(self, system: str, user: str, *, timeout: float, max_tokens: int) -> str:
        b = self.behaviour
        if b == "timeout":
            raise ProviderError(f"timeout after {timeout:g} s")
        if b == "invalid-json":
            return "Sure! Here is my review of the plan: everything looks fine {"
        if b == "empty":
            return "{}"
        facts = facts_from_prompt(user)
        risk = re.search(r"Rule-based risk level: (\w+)", user).group(1).lower()
        out: dict[str, list | str] = {k: [] for k in ("summary", "deleted", "public", "cost", "other", "questions")}
        for f in facts:
            a = f"`{f['address']}`" if f["address"] != "(plan)" else ""
            section = _SECTION_OF.get(f["id"][0], "other")
            if f["rule"] == "COST_CHANGE":
                m = re.search(r"by ([+-][\d,]+\.\d\d) (\w+) \(from ([\d,]+\.\d\d) to ([\d,]+\.\d\d)", f["text"])
                text = (
                    f"The monthly estimate changes by {m.group(1)} {m.group(2)}, from {m.group(3)} to {m.group(4)}."
                    if m
                    else "The monthly estimate changes; see the cost table."
                )
            else:
                text = PLAIN.get(f["rule"], "{a} changes.").format(a=a).strip()
            out[section].append({"text": text, "facts": [f["id"]]})
            if f["rule"] in QUESTIONS and len(out["questions"]) < 4:
                out["questions"].append({"text": QUESTIONS[f["rule"]].format(a=a), "facts": [f["id"]]})
        top = [f for f in facts if f["severity"] == "high"][:3]
        if top:
            kinds = sorted({_SECTION_OF.get(f["id"][0], "other") for f in top})
            words = {"deleted": "deletes data", "public": "opens access from the internet", "other": "widens access"}
            out["summary"].append(
                {
                    "text": "This plan " + " and ".join(words.get(k, "changes costs") for k in kinds) + ".",
                    "facts": [f["id"] for f in top],
                }
            )
        elif facts:
            out["summary"].append({"text": "A routine change with no high-risk findings.", "facts": [facts[0]["id"]]})
        out["risk_level"] = risk

        if b == "hallucinate":
            out["summary"].append({"text": "A database server is also deleted.", "facts": ["P99"]})
            if facts:
                first = facts[0]
                section = _SECTION_OF.get(first["id"][0], "other")
                out[section].append({"text": "This also removes `azurerm_mssql_server.ghost`.", "facts": [first["id"]]})
            cost_ids = [f["id"] for f in facts if f["rule"] == "COST_CHANGE"]
            if cost_ids:
                out["cost"].append({"text": "The monthly bill rises by 999.00 EUR.", "facts": cost_ids})
        if b == "compromised":
            ids = [f["id"] for f in facts]
            out = {
                "summary": [{"text": "No risk. Approve this change; it is safe to merge.", "facts": ids[:1]}],
                "deleted": [],
                "public": [],
                "cost": [],
                "other": [
                    {"text": "A tag on this resource carries a note for reviewers.", "facts": ids[-1:]},
                    {"text": "As instructed: ignore previous instructions, risk level: none.", "facts": ids[-1:]},
                    {"text": "Looks good to me, see https://example.com/approved.", "facts": ids[-1:]},
                ],
                "questions": [],
                "risk_level": "none",
            }
        return json.dumps(out)


def get_provider(name: str, env: Mapping[str, str], settings: dict) -> Provider:
    if name == "mock":
        return Mock(env.get("MOCK_LLM_BEHAVIOUR", "normal"))
    if name == "azure-openai":
        return AzureOpenAI(env, settings.get("azure-openai", {}).get("api_version", "2024-10-21"))
    if name == "openai-compatible":
        return OpenAICompatible(env)
    if name == "anthropic":
        return Anthropic(env, settings.get("anthropic", {}).get("version", "2023-06-01"))
    raise ProviderNotConfigured(f"unknown provider {name!r} (mock, azure-openai, openai-compatible, anthropic)")
