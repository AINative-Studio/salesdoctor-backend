"""SD-75: thin client for core's document e-signature API.

core exposes a small, general-purpose document e-signature primitive at
``core/src/backend/app/api/v1/endpoints/document_signatures.py`` (Issue
#11740), mounted at ``/api/v1/signatures``:

  POST /api/v1/signatures                       create a pending request
  POST /api/v1/signatures/{reference}/sign       capture the signature

This is a different service from the org *ledger* signing flow
(``core/src/backend/app/api/v1/ledger/signatures.py``) that this story's
own "Code to reuse" note names -- that ledger flow only exposes
``/{signature_id}/review`` + ``/{signature_id}/sign`` against an
*existing* signature record, and nothing in core ever calls its
`create_signature_record()` over HTTP, so there is no reachable way to
create the record that flow needs. The document e-signature API above is
reachable end-to-end (create, then sign) and is what this module calls.

This is a write call from this service's point of view: creating a
request and capturing a signature both change state in core. Same shape
as every other httpx-based client in this repo (e.g. app/connectors/
chat_completions.py): a thin async wrapper per endpoint, HTTPError (and
a non-2xx response) turned into a typed failure rather than a raw
exception leaking out, authenticating with this service's own
X-API-Key exactly as the verify call does (app/auth/ainative_auth.py).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

import httpx

from app.config import settings

_TIMEOUT_SECONDS = 10.0
_PATH = "/api/v1/signatures"


class DocumentSignatureError(Exception):
    """Raised when core's document e-signature API call fails or is
    unreachable."""


def _base_url() -> str:
    # core's document-signatures endpoint is mounted on the same AINative
    # core deployment as the verify endpoint this service already calls
    # (app/auth/ainative_auth.py) -- derive the base from that same
    # configured verify URL rather than inventing a second settings key
    # for the identical host (same approach as app/connectors/
    # chat_completions.py's _base_url()).
    verify_url = settings.ainative_verify_url
    return verify_url.split("/api/v1/")[0]


def _headers() -> dict:
    return {"X-API-Key": settings.ainative_api_key} if settings.ainative_api_key else {}


async def create_signature_request(
    *,
    document_id: str,
    document_version: str,
    signer_name: str,
    signer_email: str,
    document_hash: Optional[str] = None,
) -> Dict[str, Any]:
    """POST /api/v1/signatures -- create a pending signature request.

    Returns the created record (includes ``signing_reference``). Raises
    DocumentSignatureError on any non-2xx response or network failure --
    callers must not treat a failed call as a silently-skipped approval.
    """
    url = f"{_base_url()}{_PATH}"
    payload: Dict[str, Any] = {
        "document_id": document_id,
        "document_version": document_version,
        "signer_name": signer_name,
        "signer_email": signer_email,
    }
    if document_hash is not None:
        payload["document_hash"] = document_hash

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=_headers())
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise DocumentSignatureError(str(exc)) from exc

    return resp.json()


async def sign_request(
    *,
    signing_reference: str,
    typed_full_name: str,
    signature_fields: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """POST /api/v1/signatures/{reference}/sign -- capture the signature.

    Returns the signed record (includes ``signed_at``). Raises
    DocumentSignatureError on any non-2xx response or network failure.
    """
    url = f"{_base_url()}{_PATH}/{signing_reference}/sign"
    payload: Dict[str, Any] = {"typed_full_name": typed_full_name}
    if signature_fields is not None:
        payload["signature_fields"] = signature_fields

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=_headers())
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise DocumentSignatureError(str(exc)) from exc

    return resp.json()
