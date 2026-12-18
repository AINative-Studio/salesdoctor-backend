"""SD-73: thin client for core's chat-completions endpoint.

"Code to reuse" on the SD-73 issue names core's existing chat-completions
endpoint (`POST /api/v1/chat/completions`, per docs/api-endpoints.md's
"Already in AINative core" table) as the model call this story drafts
commentary through — the gap analysis (docs/gap-analysis.md, SD-73 row)
notes this path "exists per endpoints doc" but was "not independently
re-verified" against the live core route the way the other 18 paths in
that table were. This client calls the path as documented; nothing about
its request/response shape is invented beyond what that doc states.

This is a read-only call from this service's point of view: it sends a
prompt and returns text, never writing anything back to core. It carries
none of the "never a number" guarantee itself — that constraint is
enforced structurally, after this call returns, by
app/stores/report_edits.py's placeholder-locking logic (per the issue's
own note: "needs structural enforcement ... not prompt discipline
alone"). This module's only job is the HTTP call, same shape as every
other httpx-based connector in this repo (e.g. app/connectors/
zero_invoice.py): a thin async wrapper, HTTPError turned into a typed
failure rather than a raw exception leaking out.
"""
from __future__ import annotations

import httpx

from app.config import settings

_TIMEOUT_SECONDS = 20.0
_PATH = "/api/v1/chat/completions"


class ChatCompletionsError(Exception):
    """Raised when core's chat-completions call fails or is unreachable."""


def _base_url() -> str:
    # core's chat-completions endpoint is mounted on the same AINative
    # core deployment as the verify endpoint this service already calls
    # (app/auth/ainative_auth.py) -- derive the base from that same
    # configured verify URL rather than inventing a second settings key
    # for the identical host.
    verify_url = settings.ainative_verify_url
    return verify_url.split("/api/v1/")[0]


async def complete(prompt: str) -> str:
    """Send one prompt to core's chat-completions endpoint and return the
    model's reply text.

    Raises ChatCompletionsError on any non-2xx response or network
    failure -- callers must not treat a failed call as an empty-but-valid
    draft.
    """
    url = f"{_base_url()}{_PATH}"
    headers = {"X-API-Key": settings.ainative_api_key} if settings.ainative_api_key else {}
    payload = {
        "messages": [{"role": "user", "content": prompt}],
    }
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise ChatCompletionsError(str(exc)) from exc

    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ChatCompletionsError("Unexpected chat-completions response shape") from exc
