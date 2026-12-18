"""SD-90: thin client for core's existing ZeroMemory remember action.

"Code to reuse" on the SD-90 issue names core's ZeroMemory service
directly: `zeromemory.py`, `zeromemory_context.py`,
`services/memory/zeromemory.py`. Confirmed real by reading
`core/src/backend/app/services/memory/zeromemory.py` and its public
endpoint module `core/src/backend/app/api/v1/endpoints/zeromemory.py`
directly (not taken on the issue's word): `POST /api/v1/public/memory/v2/
remember` stores a memory and requires a `namespace`
('global' | 'project:<id>' | 'session:<id>') -- there is no silent
'global' fallback upstream (core Refs #2960), so this client always
passes an explicit namespace.

Same thin-wrapper shape as app/connectors/slack_send.py (SD-58) and
app/connectors/chat_completions.py (SD-73): derive core's base URL from
the already-configured verify URL rather than inventing a second
settings key for the identical host, and turn an HTTPError into a typed
failure rather than letting a raw exception leak out.

This is a write call by design, same justified exception slack_send.py
documents for its own write: this story's whole point ("the coach
remembers what we agreed") is recording a commitment into the shared
memory layer, not reading an external tool.

Recall-by-date is deliberately NOT implemented against core's /recall
here. Re-verified this pass: `ZeroMemory.recall()`'s `as_of` parameter
filters by when a memory's *graph edges* were valid (it joins through
`entity_edges`), not by a memory row's plain `created_at` -- and a
commitment written via `remember()` has no edges. Date-range recall is
instead served directly from this service's own company-scoped store
(app/stores/commitments.py), which already carries `agreed_date`;
`remember()` here only mirrors the commitment into ZeroMemory so it is
also recallable there by meaning, matching the issue's literal ask
without inventing a date-range capability core does not provide.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.config import settings

_TIMEOUT_SECONDS = 15.0
_REMEMBER_PATH = "/api/v1/public/memory/v2/remember"


class ZeroMemoryError(Exception):
    """Raised when core's ZeroMemory remember call fails or is unreachable."""


def _base_url() -> str:
    verify_url = settings.ainative_verify_url
    return verify_url.split("/api/v1/")[0]


async def remember(
    content: str,
    entity_id: str,
    namespace: str,
    tags: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Mirror one piece of content into core's ZeroMemory via remember().

    Raises ZeroMemoryError on any non-2xx response or network failure --
    callers must not treat a failed mirror as a silent success. Callers
    are expected to still persist the record locally regardless of this
    call's outcome (code-quality.md: a remote call's failure must never
    silently lose the caller's own record).
    """
    url = f"{_base_url()}{_REMEMBER_PATH}"
    headers = {"X-API-Key": settings.ainative_api_key} if settings.ainative_api_key else {}
    payload: dict[str, Any] = {
        "content": content,
        "entity_id": entity_id,
        "namespace": namespace,
    }
    if tags is not None:
        payload["tags"] = tags
    if metadata is not None:
        payload["metadata"] = metadata
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise ZeroMemoryError(str(exc)) from exc
    return resp.json()
