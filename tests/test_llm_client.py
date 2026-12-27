from __future__ import annotations

import json
import os
import random
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from intake.llm.client import (
    USER_AGENT,
    ChatResult,
    LLMRequestError,
    MissingApiKeyError,
    OpenCodeGoClient,
    extract_allowance,
)

API_KEY = "sk-test-secret-key-123"
CHAT_URL = "https://opencode.test/zen/go/v1/chat/completions"
USAGE_URL = "https://opencode.test/zen/go/v1/usage"
MODEL = "deepseek-v4.1-flash"
MESSAGES = [{"role": "user", "content": "hello"}]
SESSION = "11111111-1111-4111-8111-111111111111"


def chat_payload(
    content: str = "ok",
    *,
    allowance: float | None = 0.000123,
    include_usage: bool = True,
    model: str = MODEL,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": "chatcmpl-test",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }
    if include_usage:
        usage: dict[str, Any] = {
            "prompt_tokens": 11,
            "completion_tokens": 3,
            "total_tokens": 14,
            "cost": 0,
        }
        if allowance is not None:
            usage["opencode"] = {"allowance": allowance}
        body["usage"] = usage
    return body


Handler = Callable[[httpx.Request], httpx.Response]


def make_client(
    handler: Handler,
    *,
    api_key: str | None = API_KEY,
    **kwargs: Any,
) -> tuple[OpenCodeGoClient, list[float]]:
    sleeps: list[float] = []
    client = OpenCodeGoClient(
        api_key=api_key,
        chat_url=CHAT_URL,
        usage_url=USAGE_URL,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        rng=random.Random(7),
        **kwargs,
    )
    return client, sleeps


def test_chat_success_sends_expected_request_and_parses_usage() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=chat_payload())

    client, sleeps = make_client(handler)
    result = client.chat(MESSAGES, model=MODEL, max_tokens=1200, session_id=SESSION)

    assert isinstance(result, ChatResult)
    assert result.content == "ok"
    assert result.model == MODEL
    assert result.prompt_tokens == 11
    assert result.completion_tokens == 3
    assert result.total_tokens == 14
    assert result.allowance == pytest.approx(0.000123)
    assert result.attempts == 1
    assert result.finish_reason == "stop"
    assert result.session_id == SESSION
    assert isinstance(result.latency_ms, int) and result.latency_ms >= 0
    assert sleeps == []

    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == CHAT_URL
    assert request.headers["authorization"] == f"Bearer {API_KEY}"
    assert request.headers["x-opencode-session"] == SESSION
    assert request.headers["user-agent"] == USER_AGENT == "gb-intake-pilot/0.1"
    body = json.loads(request.content)
    assert body == {
        "model": MODEL,
        "messages": MESSAGES,
        "max_tokens": 1200,
        "temperature": 0.0,
    }


def test_chat_temperature_override() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=chat_payload())

    client, _ = make_client(handler)
    client.chat(MESSAGES, model=MODEL, max_tokens=32, temperature=0.2, session_id=SESSION)
    assert seen[0]["temperature"] == 0.2


def test_allowance_missing_is_none_and_cost_is_ignored() -> None:
    client, _ = make_client(lambda request: httpx.Response(200, json=chat_payload(allowance=None)))
    result = client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert result.allowance is None
    assert result.total_tokens == 14


def test_extract_allowance_reads_only_opencode_allowance() -> None:
    assert extract_allowance({"opencode": {"allowance": 0.5}}) == 0.5
    assert extract_allowance({"opencode": {"allowance": "0.25"}}) == 0.25
    assert extract_allowance({"cost": 0.99}) is None
    assert extract_allowance({"opencode": {}}) is None
    assert extract_allowance({"opencode": {"allowance": None}}) is None
    assert extract_allowance(None) is None


def test_missing_usage_in_response_yields_zero_tokens() -> None:
    client, _ = make_client(
        lambda request: httpx.Response(200, json=chat_payload(include_usage=False))
    )
    result = client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert result.prompt_tokens == 0
    assert result.completion_tokens == 0
    assert result.total_tokens == 0
    assert result.allowance is None


def test_total_tokens_falls_back_to_sum_when_absent() -> None:
    payload = chat_payload()
    del payload["usage"]["total_tokens"]

    client, _ = make_client(lambda request: httpx.Response(200, json=payload))
    result = client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert result.total_tokens == 14


def test_retries_429_then_5xx_then_success() -> None:
    calls: list[int] = []
    responses = [
        httpx.Response(429, text="rate limited"),
        httpx.Response(503, text="unavailable"),
        httpx.Response(200, json=chat_payload(content="recovered")),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return responses[len(calls) - 1]

    client, sleeps = make_client(handler)
    result = client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)

    assert result.content == "recovered"
    assert result.attempts == 3
    assert len(calls) == 3
    assert len(sleeps) == 2
    # exponential backoff with jitter in [0, 0.25) for base 0.5s
    assert 0.5 <= sleeps[0] < 0.75
    assert 1.0 <= sleeps[1] < 1.25


def test_retries_timeout_then_success() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("read timed out", request=request)
        return httpx.Response(200, json=chat_payload())

    client, sleeps = make_client(handler)
    result = client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert result.attempts == 2
    assert len(calls) == 2
    assert len(sleeps) == 1


def test_exhausted_timeouts_raise_request_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    client, sleeps = make_client(handler)
    with pytest.raises(LLMRequestError) as excinfo:
        client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert excinfo.value.attempts == 3
    assert "timed out" in str(excinfo.value)
    assert len(sleeps) == 2


def test_5xx_exhausts_retries_and_reports_status() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(502, text="bad gateway")

    client, sleeps = make_client(handler)
    with pytest.raises(LLMRequestError) as excinfo:
        client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert excinfo.value.status_code == 502
    assert excinfo.value.attempts == 3
    assert len(calls) == 3
    assert len(sleeps) == 2


def test_4xx_is_not_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(400, text="bad request")

    client, sleeps = make_client(handler)
    with pytest.raises(LLMRequestError) as excinfo:
        client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert excinfo.value.status_code == 400
    assert excinfo.value.attempts == 1
    assert len(calls) == 1
    assert sleeps == []


def test_error_messages_redact_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"invalid key {API_KEY}; header was Bearer {API_KEY}")

    client, _ = make_client(handler)
    with pytest.raises(LLMRequestError) as excinfo:
        client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    message = str(excinfo.value)
    assert API_KEY not in message
    assert "[redacted]" in message


def test_5xx_error_messages_redact_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=f"echo {API_KEY}")

    client, _ = make_client(handler)
    with pytest.raises(LLMRequestError) as excinfo:
        client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    message = str(excinfo.value)
    assert API_KEY not in message
    assert "[redacted]" in message
    assert "attempt 3/3" in message


def test_missing_api_key_raises_without_network_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("network must not be called without an API key")

    for key in (None, "", "   "):
        client, _ = make_client(handler, api_key=key)
        with pytest.raises(MissingApiKeyError):
            client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
        with pytest.raises(MissingApiKeyError):
            client.usage()


def test_session_id_is_required_and_stable_across_calls() -> None:
    sessions: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sessions.append(request.headers["x-opencode-session"])
        return httpx.Response(200, json=chat_payload())

    client, _ = make_client(handler)
    client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    # repair call for the same document keeps the same session id
    client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id="other-session")
    assert sessions == [SESSION, SESSION, "other-session"]

    with pytest.raises(ValueError):
        client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id="  ")
    assert len(sessions) == 3


def test_non_json_response_raises_request_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>gateway</html>")

    client, _ = make_client(handler)
    with pytest.raises(LLMRequestError) as excinfo:
        client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert "not JSON" in str(excinfo.value)


def test_unexpected_response_shape_raises_request_error() -> None:
    client, _ = make_client(lambda request: httpx.Response(200, json={"choices": []}))
    with pytest.raises(LLMRequestError) as excinfo:
        client.chat(MESSAGES, model=MODEL, max_tokens=16, session_id=SESSION)
    assert "unexpected chat response shape" in str(excinfo.value)


def test_no_automatic_model_fallback() -> None:
    seen_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_models.append(json.loads(request.content)["model"])
        return httpx.Response(503, text="model unavailable")

    client, _ = make_client(handler)
    with pytest.raises(LLMRequestError):
        client.chat(MESSAGES, model="my-override-model", max_tokens=16, session_id=SESSION)
    assert seen_models == ["my-override-model"] * 3


def test_usage_meters_get_with_auth_and_retry() -> None:
    seen: list[httpx.Request] = []
    responses = [httpx.Response(503, text="busy"), httpx.Response(200, json={"ok": True})]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return responses[len(seen) - 1]

    client, sleeps = make_client(handler)
    data = client.usage()
    assert data == {"ok": True}
    assert len(seen) == 2
    assert len(sleeps) == 1
    request = seen[0]
    assert request.method == "GET"
    assert str(request.url) == USAGE_URL
    assert request.headers["authorization"] == f"Bearer {API_KEY}"
    assert request.headers["user-agent"] == USER_AGENT
    assert "x-opencode-session" not in request.headers


def test_usage_non_object_response_raises() -> None:
    client, _ = make_client(lambda request: httpx.Response(200, json=[1, 2, 3]))
    with pytest.raises(LLMRequestError):
        client.usage()


@pytest.mark.live
@pytest.mark.skipif(not os.environ.get("OPENCODE_API_KEY"), reason="OPENCODE_API_KEY not set")
def test_live_chat_smoke() -> None:
    """One real request; excluded from CI via ``-m 'not live'``."""
    from intake.config import Settings

    settings = Settings()
    with OpenCodeGoClient(
        api_key=settings.api_key,
        chat_url=settings.intake_chat_url,
        usage_url=settings.intake_usage_url,
        timeout_s=settings.intake_request_timeout_s,
    ) as client:
        result = client.chat(
            [{"role": "user", "content": "Reply with the single word: ok"}],
            model=settings.intake_model,
            max_tokens=16,
            session_id="22222222-2222-4222-8222-222222222222",
        )
    assert result.total_tokens > 0
    assert result.content.strip()
