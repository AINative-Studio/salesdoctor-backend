"""SD-40: thin client for core's existing emails/send endpoint.

Covers app/connectors/email_send.py directly -- the HTTP call shape,
success path, and error typing that app/jobs/daily_moves_email.py's own
tests monkeypatch around rather than exercise.
"""
import httpx

import app.connectors.email_send as email_send
from app.config import settings


def test_send_email_posts_to_cores_send_endpoint_with_expected_payload(respx_mock):
    route = respx_mock.post(
        "https://api.ainative.studio/api/v1/public/v1/emails/send"
    ).mock(return_value=httpx.Response(200, json={"success": True}))

    import asyncio

    asyncio.run(
        email_send.send_email(
            to_email="sales@example.com",
            subject="Your moves today",
            html_body="<html><body>hi</body></html>",
        )
    )

    assert route.called
    sent = route.calls[0].request
    import json

    body = json.loads(sent.content)
    assert body["to"] == ["sales@example.com"]
    assert body["subject"] == "Your moves today"
    assert body["html_body"] == "<html><body>hi</body></html>"


def test_send_email_raises_email_send_error_on_non_2xx(respx_mock):
    respx_mock.post("https://api.ainative.studio/api/v1/public/v1/emails/send").mock(
        return_value=httpx.Response(500, json={"detail": "boom"})
    )

    import asyncio

    raised = False
    try:
        asyncio.run(
            email_send.send_email(
                to_email="sales@example.com",
                subject="Your moves today",
                html_body="<html></html>",
            )
        )
    except email_send.EmailSendError:
        raised = True

    assert raised


def test_send_email_raises_email_send_error_on_network_failure(respx_mock):
    respx_mock.post("https://api.ainative.studio/api/v1/public/v1/emails/send").mock(
        side_effect=httpx.ConnectError("boom")
    )

    import asyncio

    raised = False
    try:
        asyncio.run(
            email_send.send_email(
                to_email="sales@example.com",
                subject="Your moves today",
                html_body="<html></html>",
            )
        )
    except email_send.EmailSendError:
        raised = True

    assert raised


def test_send_email_includes_api_key_header_when_configured(respx_mock, monkeypatch):
    monkeypatch.setattr(settings, "ainative_api_key", "test-key-123")
    route = respx_mock.post(
        "https://api.ainative.studio/api/v1/public/v1/emails/send",
        headers={"X-API-Key": "test-key-123"},
    ).mock(return_value=httpx.Response(200, json={"success": True}))

    import asyncio

    asyncio.run(
        email_send.send_email(
            to_email="sales@example.com",
            subject="Your moves today",
            html_body="<html></html>",
        )
    )

    assert route.called
