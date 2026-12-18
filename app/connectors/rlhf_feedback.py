"""SD-38: thin client for core's platform RLHF feedback service.

core exposes the real, documented RLHF endpoints at
``core/src/backend/app/api/v1/endpoints/rlhf.py`` (read directly before
this module was written), mounted at ``/api/v1/projects/{project_id}``:

  POST /{project_id}/rlhf/interactions   log an interaction, returns
                                          its interaction_id
  POST /{project_id}/rlhf/feedback       record feedback against an
                                          existing interaction_id

This story's "Code to reuse" note names the feedback endpoint directly
("Reuse as is (platform) / Build new (wiring)") -- confirmed real,
working RLHFService. But core's own schema
(core/src/backend/app/main.py's RLHF table setup) puts a real foreign
key on it: ``rlhf_feedback.interaction_id REFERENCES
rlhf_interactions(id)``. There is no reachable way to post feedback for
an id that was never logged as an interaction first, so this module
calls both endpoints: ``log_interaction`` once per alert (the alert
being voted on *is* the "interaction" a person is rating -- same shape
as a human judging an AI suggestion), then ``submit_feedback`` against
the interaction_id that call returns. app/routers/alert_votes.py caches
that interaction_id per alert so a changed vote reuses it rather than
logging a duplicate interaction.

This is a write call from this service's point of view: both endpoints
change state in core (AC: "Votes are stored through the platform
feedback service" -- this module is where that happens, not a local
store standing in for it). Same shape as every other httpx-based client
in this repo (e.g. app/connectors/document_signatures.py,
app/connectors/ledger_kpis.py): a thin async wrapper per endpoint,
HTTPError (and a non-2xx response) turned into a typed failure rather
than a raw exception leaking out, authenticating with this service's
own X-API-Key exactly as the verify call does
(app/auth/ainative_auth.py).

Caution from the issue: core has three other RLHF-shaped endpoints
(rlhf_dashboard.py, rlhf_export.py, and the internal improvement-report
router) -- this module only ever calls the two paths above, never those.
"""
from __future__ import annotations

from typing import Any, Dict, Literal, Optional

import httpx

from app.config import settings

_TIMEOUT_SECONDS = 10.0

VoteFeedbackType = Literal["thumbs_up", "thumbs_down"]


class RlhfFeedbackError(Exception):
    """Raised when core's platform RLHF service call fails or is
    unreachable."""


def _base_url() -> str:
    # The RLHF endpoints are mounted on the same AINative core
    # deployment as the verify endpoint this service already calls
    # (app/auth/ainative_auth.py) -- derive the base from that same
    # configured verify URL rather than inventing a second settings key
    # for the identical host (same approach as app/connectors/
    # ledger_kpis.py's and document_signatures.py's _base_url()).
    verify_url = settings.ainative_verify_url
    return verify_url.split("/api/v1/")[0]


def _headers() -> dict:
    return {"X-API-Key": settings.ainative_api_key} if settings.ainative_api_key else {}


async def log_interaction(
    *,
    project_id: str,
    prompt: str,
    response: str,
    agent_id: str,
    session_id: str,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """POST /{project_id}/rlhf/interactions -- log the interaction a vote
    will be recorded against.

    Returns the created record (includes ``interaction_id``). Raises
    RlhfFeedbackError on any non-2xx response or network failure --
    callers must not treat a failed call as a silently-skipped vote.
    """
    url = f"{_base_url()}/api/v1/projects/{project_id}/rlhf/interactions"
    payload: Dict[str, Any] = {
        "prompt": prompt,
        "response": response,
        "agent_id": agent_id,
        "session_id": session_id,
        "context": context or {},
    }

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=_headers())
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise RlhfFeedbackError(str(exc)) from exc

    return resp.json()


async def submit_feedback(
    *,
    project_id: str,
    interaction_id: str,
    feedback_type: VoteFeedbackType,
    comment: Optional[str] = None,
) -> Dict[str, Any]:
    """POST /{project_id}/rlhf/feedback -- record a vote as feedback
    against an already-logged interaction.

    Returns the created record. Raises RlhfFeedbackError on any non-2xx
    response or network failure.
    """
    url = f"{_base_url()}/api/v1/projects/{project_id}/rlhf/feedback"
    payload: Dict[str, Any] = {
        "interaction_id": interaction_id,
        "feedback_type": feedback_type,
    }
    if comment is not None:
        payload["comment"] = comment

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=_headers())
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise RlhfFeedbackError(str(exc)) from exc

    return resp.json()
