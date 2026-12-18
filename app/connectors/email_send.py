"""SD-40: thin client for core's existing multi-provider email send
endpoint.

"Code to reuse" on the SD-40 issue names core's existing send endpoint,
confirmed real: `core/src/backend/app/api/v1/endpoints/emails.py` --
`POST /send`, mounted at `/public/v1/emails` (so `POST
/api/v1/public/v1/emails/send`), with a working Resend-backed health
check (same file's `GET /health`). Same shape as
app/connectors/slack_send.py (SD-58): a thin async wrapper around one
core endpoint, deriving core's base URL from the already-configured
verify URL rather than inventing a second settings key for the identical
host, with HTTPError turned into a typed failure rather than a raw
exception leaking out.

This is a write call by design, same note as slack_send.py's: it is the
one piece of this story that is NOT read-only, because the story itself
is "deliver an email," not "read a tool." The DoD's "Read-only
connectors" requirement applies to the connectors that read external
tools into this service (HubSpot, Slack's own message history, etc.);
core's emails/send endpoint is the existing, already-shipped write path
this story is required to call, not a new connector added to
CONNECTOR_REGISTRY.
"""
from __future__ import annotations

import httpx

from app.config import settings

_TIMEOUT_SECONDS = 15.0
_PATH = "/api/v1/public/v1/emails/send"


class EmailSendError(Exception):
    """Raised when core's emails/send endpoint call fails or is unreachable."""


def _base_url() -> str:
    verify_url = settings.ainative_verify_url
    return verify_url.split("/api/v1/")[0]


async def send_email(to_email: str, subject: str, html_body: str) -> None:
    """Send one email through core's existing multi-provider send
    endpoint (Resend-backed, per that endpoint's health check).

    Raises EmailSendError on any non-2xx response or network failure --
    callers must not treat a failed send as a silent success.
    """
    url = f"{_base_url()}{_PATH}"
    headers = {"X-API-Key": settings.ainative_api_key} if settings.ainative_api_key else {}
    payload = {
        "to": [to_email],
        "subject": subject,
        "html_body": html_body,
    }
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise EmailSendError(str(exc)) from exc
