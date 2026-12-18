"""SD-70: thin client for core's platform Ledger KPI dashboard service.

core exposes the real, documented Ledger KPI endpoints at
``core/src/backend/app/api/v1/ledger/kpis.py`` (read directly before this
module was written):

  GET /api/v1/ledger/kpis/summary   KPI summary cards (cash_on_hand,
                                     burn_rate, runway_months,
                                     total_revenue, ... -- see
                                     kpis_service.py's _HOME_CARD_ORDER)
  GET /api/v1/ledger/kpis/trends    time-series points per metric

This repo's "Code to reuse" note on the issue says "Reuse as is" -- there
is no portable business logic to port, only a real HTTP endpoint to call.
Ledger resolves ``organization_id`` itself, server-side, from the caller's
authenticated identity (core/src/backend/app/services/ledger/ledger_auth.py
-- read directly: `get_ledger_tenant_context` derives the tenant strictly
from `get_current_user_or_api_key`, never from a client-supplied
parameter), so this client authenticates with this service's own
platform-level AINative API key exactly as app/connectors/
document_signatures.py already does for the same core deployment -- it
never passes a company or organization id on the wire itself.

Read-only by design (AC + DoD "Read-only connectors"): every call this
module makes is a GET against Ledger's own dashboard read endpoints.
Nothing here creates, updates, or deletes anything in Ledger.

No AI arithmetic (DoD): this module does no scoring or computation on the
numbers it returns -- it only forwards Ledger's own already-computed
metric values and deltas, same discipline as every other connector in
this contract.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

import httpx

from app.config import settings

_TIMEOUT_SECONDS = 10.0
_SUMMARY_PATH = "/api/v1/ledger/kpis/summary"
_TRENDS_PATH = "/api/v1/ledger/kpis/trends"


class LedgerKpisError(Exception):
    """Raised when core's Ledger KPI service call fails or is unreachable."""


def _base_url() -> str:
    # Ledger's KPI endpoints are mounted on the same AINative core
    # deployment as the verify endpoint this service already calls
    # (app/auth/ainative_auth.py) -- derive the base from that same
    # configured verify URL rather than inventing a second settings key
    # for the identical host (same approach as app/connectors/
    # document_signatures.py's _base_url()).
    verify_url = settings.ainative_verify_url
    return verify_url.split("/api/v1/")[0]


def _headers() -> dict:
    return {"X-API-Key": settings.ainative_api_key} if settings.ainative_api_key else {}


async def get_kpi_summary(period_id: Optional[str] = None) -> Dict[str, Any]:
    """GET /api/v1/ledger/kpis/summary -- KPI summary cards.

    Returns the parsed response body verbatim (``{"metrics": [...],
    "period_id": ..., "organization_id": ...}``). Raises LedgerKpisError
    on any non-2xx response or network failure -- callers must not treat
    a failed call as a silently-empty summary.
    """
    url = f"{_base_url()}{_SUMMARY_PATH}"
    params: Dict[str, Any] = {}
    if period_id is not None:
        params["period_id"] = period_id

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(url, params=params, headers=_headers())
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise LedgerKpisError(str(exc)) from exc

    return resp.json()


async def get_trends(
    metric_names: list[str], months: Optional[int] = None
) -> Dict[str, Any]:
    """GET /api/v1/ledger/kpis/trends -- time-series points per metric.

    ``metric_names`` is comma-joined to match Ledger's own contract
    (kpis.py: "comma-separated (not repeated params)"). Raises
    LedgerKpisError on any non-2xx response or network failure.
    """
    url = f"{_base_url()}{_TRENDS_PATH}"
    params: Dict[str, Any] = {"metrics": ",".join(metric_names)}
    if months is not None:
        params["months"] = months

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(url, params=params, headers=_headers())
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise LedgerKpisError(str(exc)) from exc

    return resp.json()
