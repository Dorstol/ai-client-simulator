from __future__ import annotations

import json
from collections.abc import Callable

import anthropic
import httpx2
import pytest
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient
from src.core.config import settings
from src.core.exceptions import AppException, NonRetryable
from src.core.llm import (
    REQUEST_TIMEOUT_SECONDS,
    LLMClient,
    LLMError,
    LLMMessage,
    LLMResponseUnusable,
    get_llm_client,
)

SECRET_PROMPT = "secret-system-prompt-text"
Handler = Callable[[httpx2.Request], httpx2.Response]


def message_body(
    content: list[dict[str, object]], stop_reason: str = "end_turn"
) -> dict[str, object]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


def client_with(handler: Handler) -> LLMClient:
    sdk = AsyncAnthropic(
        api_key="test-key",
        http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )
    return LLMClient(sdk)


async def complete(client: LLMClient) -> str:
    return await client.complete(
        SECRET_PROMPT,
        [
            LLMMessage(role="user", content="Hi"),
            LLMMessage(role="assistant", content="Hello"),
            LLMMessage(role="user", content="Price?"),
        ],
        max_tokens=321,
    )


async def test_complete_sends_request_and_returns_text() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json=message_body([{"type": "text", "text": "Hi!"}]))

    assert await complete(client_with(handler)) == "Hi!"

    [body] = seen
    assert body["model"] == settings.llm_model
    assert body["system"] == SECRET_PROMPT
    assert body["max_tokens"] == 321
    assert body["output_config"] == {"effort": "low"}
    assert body["messages"] == [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello"},
        {"role": "user", "content": "Price?"},
    ]


async def test_complete_ignores_thinking_blocks() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        content: list[dict[str, object]] = [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "text", "text": "Part one. "},
            {"type": "text", "text": "Part two."},
        ]
        return httpx2.Response(200, json=message_body(content))

    assert await complete(client_with(handler)) == "Part one. Part two."


async def test_api_error_is_wrapped_without_leaking_the_prompt() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        error = {"type": "overloaded_error", "message": f"Overloaded {SECRET_PROMPT}"}
        return httpx2.Response(529, json={"type": "error", "error": error})

    with pytest.raises(LLMError) as caught:
        await complete(client_with(handler))

    assert isinstance(caught.value, AppException)
    assert isinstance(caught.value.__cause__, anthropic.APIStatusError)
    assert "529" in str(caught.value)
    assert SECRET_PROMPT not in str(caught.value)


async def test_connection_error_is_wrapped() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("network down", request=request)

    with pytest.raises(LLMError) as caught:
        await complete(client_with(handler))

    assert isinstance(caught.value.__cause__, anthropic.APIConnectionError)


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
async def test_unusable_stop_reason_raises(stop_reason: str) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = message_body([{"type": "text", "text": '{"text": "cut'}], stop_reason)
        return httpx2.Response(200, json=body)

    with pytest.raises(LLMResponseUnusable) as caught:
        await complete(client_with(handler))

    assert stop_reason in str(caught.value)
    # Asking again would cost another call for the same refusal or cut-off: do not retry.
    assert isinstance(caught.value, NonRetryable)
    assert isinstance(caught.value, LLMError)


async def test_transient_api_errors_stay_retryable() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}})

    with pytest.raises(LLMError) as caught:
        await complete(client_with(handler))

    assert not isinstance(caught.value, NonRetryable)


async def test_response_without_text_raises() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        content: list[dict[str, object]] = [{"type": "thinking", "thinking": "", "signature": "s"}]
        return httpx2.Response(200, json=message_body(content))

    with pytest.raises(LLMError):
        await complete(client_with(handler))


def test_default_client_uses_settings_model_and_bounded_timeout() -> None:
    client = LLMClient()

    assert client.model == settings.llm_model
    assert client.sdk.timeout == REQUEST_TIMEOUT_SECONDS
    assert get_llm_client() is get_llm_client()


def test_default_client_disables_sdk_retries() -> None:
    assert LLMClient().sdk.max_retries == 0
