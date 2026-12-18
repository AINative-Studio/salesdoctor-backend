"""SD-42: thin client for core's content-quarantine endpoint.

"Code to reuse" on the SD-42 issue names core's existing quarantine
endpoint (confirmed real at `core/src/backend/app/api/v1/endpoints/
security_quarantine.py`: `POST /api/v1/public/security/quarantine`,
mounted exactly where docs/api-endpoints.md's "Clean call text" row
claims) as the sanitizer call text must pass through before any AI
reads it. Per the issue's "Code to reuse" note, this endpoint needs zero
changes -- this module is a pure wiring client, same shape as every
other httpx-based connector in this repo (e.g. app/connectors/
chat_completions.py): a thin async wrapper, HTTPError turned into a
typed failure rather than a raw exception leaking out.

Request/response fields mirror core's QuarantineRequest/QuarantineResponse
schemas exactly (content, content_type, strip_links / sanitized,
threats_detected, stripped_count, safe_to_use) -- nothing here is
invented beyond what that real file defines.
"""
from __future__ import annotations

from typing import List, Literal

import httpx
from pydantic import BaseModel

from app.config import settings

_TIMEOUT_SECONDS = 20.0
_PATH = "/api/v1/public/security/quarantine"

ContentType = Literal["pdf_extract", "html", "ocr", "markdown"]


class QuarantineError(Exception):
    """Raised when core's quarantine call fails or is unreachable."""


class QuarantineResult(BaseModel):
    sanitized: str
    threats_detected: List[str]
    stripped_count: int
    safe_to_use: bool


def _base_url() -> str:
    # core's quarantine endpoint is mounted on the same AINative core
    # deployment as the verify endpoint this service already calls
    # (app/auth/ainative_auth.py) -- derive the base from that same
    # configured verify URL rather than inventing a second settings key
    # for the identical host (same convention as
    # app/connectors/chat_completions.py's _base_url()).
    verify_url = settings.ainative_verify_url
    return verify_url.split("/api/v1/")[0]


async def quarantine_text(
    content: str,
    content_type: ContentType = "markdown",
    strip_links: bool = True,
) -> QuarantineResult:
    """Sanitize raw call text through core's quarantine service before it
    is ever passed to an AI call (AC: "Call text passes through the
    platform text cleaner first").

    Raises QuarantineError on any non-2xx response or network failure --
    callers must not treat a failed call as a no-op pass-through, since
    that would let unsanitized text (and any hidden instructions in it)
    reach an AI call.
    """
    url = f"{_base_url()}{_PATH}"
    headers = {"X-API-Key": settings.ainative_api_key} if settings.ainative_api_key else {}
    payload = {
        "content": content,
        "content_type": content_type,
        "strip_links": strip_links,
    }
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise QuarantineError(str(exc)) from exc

    data = resp.json()
    try:
        return QuarantineResult(
            sanitized=data["sanitized"],
            threats_detected=data["threats_detected"],
            stripped_count=data["stripped_count"],
            safe_to_use=data["safe_to_use"],
        )
    except KeyError as exc:
        raise QuarantineError("Unexpected quarantine response shape") from exc
