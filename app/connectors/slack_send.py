"""SD-58: thin client for core's existing Slack send action.

"Code to reuse" on the SD-58 issue names core's existing write-back
action, confirmed real: `core/src/backend/app/api/v1/endpoints/
memory_actions.py:6` -- `POST /api/v1/public/memory/v2/actions/
slack/send`. Same shape as app/connectors/chat_completions.py (SD-73): a
thin async wrapper around one core endpoint, deriving core's base URL
from the already-configured verify URL rather than inventing a second
settings key for the identical host, with HTTPError turned into a typed
failure rather than a raw exception leaking out.

This is a write call by design -- it is the one piece of this story that
is NOT read-only, because the story itself is "deliver a message," not
"read a tool." The DoD's "Read-only connectors" requirement applies to
the connectors that read external tools into this service (HubSpot,
Slack's own message history, etc.); core's slack/send action is the
existing, already-shipped write path this story is required to call, not
a new connector added to CONNECTOR_REGISTRY.
"""
from __future__ import annotations

import httpx

from app.config import settings

_TIMEOUT_SECONDS = 15.0
_PATH = "/api/v1/public/memory/v2/actions/slack/send"


class SlackSendError(Exception):
    """Raised when core's slack/send action call fails or is unreachable."""


def _base_url() -> str:
    verify_url = settings.ainative_verify_url
    return verify_url.split("/api/v1/")[0]


async def send_slack_message(channel: str, message: str) -> None:
    """Send one Slack message through core's existing slack/send action.

    Raises SlackSendError on any non-2xx response or network failure --
    callers must not treat a failed send as a silent success.
    """
    url = f"{_base_url()}{_PATH}"
    headers = {"X-API-Key": settings.ainative_api_key} if settings.ainative_api_key else {}
    payload = {"channel": channel, "message": message}
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise SlackSendError(str(exc)) from exc
