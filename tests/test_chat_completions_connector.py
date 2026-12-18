"""SD-73: thin client for core's chat-completions endpoint
(app/connectors/chat_completions.py).

This connector has no dedicated test coverage elsewhere in the suite --
these tests exercise its success path and every documented failure mode
(non-2xx response, network failure, malformed response shape) directly
against the module, using respx to mock core's HTTP endpoint exactly as
app/connectors/chat_completions.py's own docstring describes it.
"""
import asyncio

import httpx
import pytest

from app.config import settings
from app.connectors.chat_completions import ChatCompletionsError, complete

COMPLETIONS_URL = "https://api.ainative.studio/api/v1/chat/completions"


def test_complete_returns_the_models_reply_text(respx_mock):
    respx_mock.post(COMPLETIONS_URL).mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Draft commentary here."}}]},
        )
    )

    result = asyncio.run(complete("Summarize this week's KPIs"))

    assert result == "Draft commentary here."


def test_complete_sends_the_prompt_as_a_single_user_message(respx_mock):
    route = respx_mock.post(COMPLETIONS_URL).mock(
        return_value=httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}]}
        )
    )

    asyncio.run(complete("hello there"))

    assert route.called
    sent_body = route.calls[0].request.content
    import json as _json

    payload = _json.loads(sent_body)
    assert payload == {"messages": [{"role": "user", "content": "hello there"}]}


def test_complete_sends_the_configured_api_key_header(respx_mock):
    route = respx_mock.post(COMPLETIONS_URL).mock(
        return_value=httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}]}
        )
    )
    original_key = settings.ainative_api_key
    settings.ainative_api_key = "test-api-key-123"
    try:
        asyncio.run(complete("hi"))
    finally:
        settings.ainative_api_key = original_key

    assert route.calls[0].request.headers["X-API-Key"] == "test-api-key-123"


def test_complete_raises_typed_error_on_non_2xx_response(respx_mock):
    respx_mock.post(COMPLETIONS_URL).mock(
        return_value=httpx.Response(500, json={"detail": "internal error"})
    )

    with pytest.raises(ChatCompletionsError):
        asyncio.run(complete("hi"))


def test_complete_raises_typed_error_on_network_failure(respx_mock):
    respx_mock.post(COMPLETIONS_URL).mock(
        side_effect=httpx.ConnectError("connection refused")
    )

    with pytest.raises(ChatCompletionsError):
        asyncio.run(complete("hi"))


def test_complete_raises_typed_error_on_timeout(respx_mock):
    respx_mock.post(COMPLETIONS_URL).mock(
        side_effect=httpx.TimeoutException("timed out")
    )

    with pytest.raises(ChatCompletionsError):
        asyncio.run(complete("hi"))


def test_complete_raises_typed_error_when_choices_is_missing(respx_mock):
    respx_mock.post(COMPLETIONS_URL).mock(return_value=httpx.Response(200, json={}))

    with pytest.raises(ChatCompletionsError, match="Unexpected chat-completions response shape"):
        asyncio.run(complete("hi"))


def test_complete_raises_typed_error_when_choices_is_empty(respx_mock):
    respx_mock.post(COMPLETIONS_URL).mock(
        return_value=httpx.Response(200, json={"choices": []})
    )

    with pytest.raises(ChatCompletionsError, match="Unexpected chat-completions response shape"):
        asyncio.run(complete("hi"))


def test_complete_raises_typed_error_when_message_content_is_missing(respx_mock):
    respx_mock.post(COMPLETIONS_URL).mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {}}]})
    )

    with pytest.raises(ChatCompletionsError, match="Unexpected chat-completions response shape"):
        asyncio.run(complete("hi"))


def test_complete_raises_typed_error_when_choices_is_wrong_type(respx_mock):
    respx_mock.post(COMPLETIONS_URL).mock(
        return_value=httpx.Response(200, json={"choices": "not-a-list"})
    )

    with pytest.raises(ChatCompletionsError, match="Unexpected chat-completions response shape"):
        asyncio.run(complete("hi"))
