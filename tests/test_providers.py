from __future__ import annotations

import json

import pytest

from reviewer.providers import (
    Anthropic,
    AzureOpenAI,
    Mock,
    OpenAICompatible,
    ProviderError,
    ProviderNotConfigured,
    get_provider,
)

CHAT_OK = {"choices": [{"finish_reason": "stop", "message": {"content": '{"summary": []}'}}]}


def call(provider, timeout=5.0):
    return provider.complete("system text", "user text", timeout=timeout, max_tokens=300)


def test_azure_openai_request_shape_with_key(http_server):
    srv = http_server([(200, CHAT_OK)])
    p = AzureOpenAI({"LLM_ENDPOINT": srv.url, "LLM_MODEL": "review-dep", "LLM_API_KEY": "k1"}, "2024-10-21")
    assert call(p) == '{"summary": []}'
    req = srv.requests[0]
    assert req["path"] == "/openai/deployments/review-dep/chat/completions?api-version=2024-10-21"
    assert req["headers"]["api-key"] == "k1"
    body = json.loads(req["body"])
    assert body["temperature"] == 0
    assert body["response_format"] == {"type": "json_object"}
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_azure_openai_entra_token_and_api_version_override(http_server):
    srv = http_server([(200, CHAT_OK)])
    env = {
        "LLM_ENDPOINT": srv.url,
        "LLM_MODEL": "d",
        "AZURE_OPENAI_AD_TOKEN": "tok",
        "AZURE_OPENAI_API_VERSION": "2025-01-01",
    }
    call(AzureOpenAI(env, "2024-10-21"))
    assert srv.requests[0]["headers"]["authorization"] == "Bearer tok"
    assert "api-version=2025-01-01" in srv.requests[0]["path"]


def test_openai_compatible_request_shape(http_server):
    srv = http_server([(200, CHAT_OK)])
    call(OpenAICompatible({"LLM_ENDPOINT": srv.url + "/v1", "LLM_MODEL": "m", "LLM_API_KEY": "k"}))
    req = srv.requests[0]
    assert req["path"] == "/v1/chat/completions"
    assert req["headers"]["authorization"] == "Bearer k"
    assert json.loads(req["body"])["model"] == "m"


def test_anthropic_request_shape(http_server):
    srv = http_server([(200, {"content": [{"type": "text", "text": '{"summary": []}'}]})])
    out = call(Anthropic({"LLM_ENDPOINT": srv.url, "LLM_MODEL": "m", "LLM_API_KEY": "k"}, "2023-06-01"))
    assert out == '{"summary": []}'
    req = srv.requests[0]
    assert req["path"] == "/v1/messages"
    assert req["headers"]["x-api-key"] == "k" and req["headers"]["anthropic-version"] == "2023-06-01"
    body = json.loads(req["body"])
    assert body["system"] == "system text" and body["temperature"] == 0


def test_http_errors_timeouts_and_bad_shapes_raise_provider_error(http_server):
    env = {"LLM_MODEL": "d", "LLM_API_KEY": "k"}
    srv = http_server([(500, {"error": "boom"})])
    with pytest.raises(ProviderError, match="HTTP 500"):
        call(AzureOpenAI({**env, "LLM_ENDPOINT": srv.url}, "v"))
    slow = http_server([(200, CHAT_OK)], delay=2)
    with pytest.raises(ProviderError, match="timeout"):
        call(AzureOpenAI({**env, "LLM_ENDPOINT": slow.url}, "v"), timeout=0.5)
    filt = http_server([(200, {"choices": [{"finish_reason": "content_filter", "message": {"content": None}}]})])
    with pytest.raises(ProviderError, match="content filter"):
        call(AzureOpenAI({**env, "LLM_ENDPOINT": filt.url}, "v"))
    shape = http_server([(200, {"unexpected": True})])
    with pytest.raises(ProviderError, match="unexpected response"):
        call(OpenAICompatible({**env, "LLM_ENDPOINT": shape.url}))


def test_unreachable_endpoint(http_server):
    srv = http_server()
    url = srv.url
    srv.shutdown()
    srv.server_close()
    with pytest.raises(ProviderError, match="cannot reach|timeout"):
        call(AzureOpenAI({"LLM_ENDPOINT": url, "LLM_MODEL": "d", "LLM_API_KEY": "k"}, "v"), timeout=2)


def test_plain_http_to_a_remote_host_is_refused():
    p = AzureOpenAI({"LLM_ENDPOINT": "http://example.com", "LLM_MODEL": "d", "LLM_API_KEY": "k"}, "v")
    with pytest.raises(ProviderNotConfigured, match="https"):
        call(p)


@pytest.mark.parametrize("name", ["azure-openai", "openai-compatible", "anthropic"])
def test_missing_settings_are_reported(name):
    with pytest.raises(ProviderNotConfigured):
        get_provider(name, {}, {})


def test_unknown_provider():
    with pytest.raises(ProviderNotConfigured, match="unknown provider"):
        get_provider("gpt", {}, {})


def test_mock_is_default_and_behaviour_comes_from_env():
    assert isinstance(get_provider("mock", {}, {}), Mock)
    assert get_provider("mock", {"MOCK_LLM_BEHAVIOUR": "timeout"}, {}).behaviour == "timeout"
    with pytest.raises(ProviderError, match="timeout"):
        call(Mock("timeout"))
    assert call(Mock("empty")) == "{}"
    assert not call(Mock("invalid-json")).startswith("{")
