"""SD-58: thin client for core's existing Slack send action
(app/connectors/slack_send.py).

This connector has no dedicated test coverage elsewhere in the suite --
these tests exercise send_slack_message()'s success path and every
documented failure mode (non-2xx response, network failure) directly
against the module, using respx to mock core's HTTP endpoint exactly as
the module's own docstring describes it.
"""
import asyncio

import httpx
import pytest

from app.config import settings
from app.connectors.slack_send import SlackSendError, send_slack_message

SLACK_SEND_URL = "https://api.ainative.studio/api/v1/public/memory/v2/actions/slack/send"


def test_send_slack_message_posts_channel_and_message(respx_mock):
    route = respx_mock.post(SLACK_SEND_URL).mock(return_value=httpx.Response(200, json={"ok": True}))

    asyncio.run(send_slack_message("#general", "Report is ready"))

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert payload == {"channel": "#general", "message": "Report is ready"}


def test_send_slack_message_sends_the_configured_api_key_header(respx_mock):
    route = respx_mock.post(SLACK_SEND_URL).mock(return_value=httpx.Response(200, json={"ok": True}))
    original_key = settings.ainative_api_key
    settings.ainative_api_key = "test-api-key-123"
    try:
        asyncio.run(send_slack_message("#general", "hi"))
    finally:
        settings.ainative_api_key = original_key

    assert route.calls[0].request.headers["X-API-Key"] == "test-api-key-123"


def test_send_slack_message_sends_no_api_key_header_when_unset(respx_mock):
    route = respx_mock.post(SLACK_SEND_URL).mock(return_value=httpx.Response(200, json={"ok": True}))
    original_key = settings.ainative_api_key
    settings.ainative_api_key = ""
    try:
        asyncio.run(send_slack_message("#general", "hi"))
    finally:
        settings.ainative_api_key = original_key

    assert "X-API-Key" not in route.calls[0].request.headers


def test_send_slack_message_returns_none_on_success(respx_mock):
    respx_mock.post(SLACK_SEND_URL).mock(return_value=httpx.Response(200, json={"ok": True}))

    result = asyncio.run(send_slack_message("#general", "hi"))

    assert result is None


def test_send_slack_message_raises_typed_error_on_non_2xx_response(respx_mock):
    respx_mock.post(SLACK_SEND_URL).mock(
        return_value=httpx.Response(403, json={"detail": "channel not allowed"})
    )

    with pytest.raises(SlackSendError):
        asyncio.run(send_slack_message("#general", "hi"))


def test_send_slack_message_raises_typed_error_on_network_failure(respx_mock):
    respx_mock.post(SLACK_SEND_URL).mock(side_effect=httpx.ConnectError("connection refused"))

    with pytest.raises(SlackSendError):
        asyncio.run(send_slack_message("#general", "hi"))


def test_send_slack_message_raises_typed_error_on_timeout(respx_mock):
    respx_mock.post(SLACK_SEND_URL).mock(side_effect=httpx.TimeoutException("timed out"))

    with pytest.raises(SlackSendError):
        asyncio.run(send_slack_message("#general", "hi"))
