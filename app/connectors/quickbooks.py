"""SD-68: As a company, I want a QuickBooks connector, so that expenses by
category show.

AC: "A sync reads expenses by category, read-only, using the platform
Ledger connection."

core's Ledger already holds the QuickBooks connection (OAuth, token refresh,
sync into its fact tables). This connector reads the result through
`GET /api/v1/ledger/kpis/breakdowns?type=expense&group_by=category_id`
instead of calling Intuit itself, so no QuickBooks credential or token
lives in this service. Authentication is this service's platform AINative
API key (same pattern as app/connectors/ledger_kpis.py); Ledger resolves the
organization server-side from that key.

Read-only: GET only. No AI arithmetic: category amounts are stored exactly
as Ledger returns them.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.config import settings
from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_TIMEOUT_SECONDS = 15.0
_PATH = "/api/v1/ledger/kpis/breakdowns"
_PARAMS = {"type": "expense", "group_by": "category_id"}


def _base_url() -> str:
    return settings.ainative_verify_url.split("/api/v1/")[0]


@register_connector
class QuickBooksConnector(BaseConnector):
    """Read-only expenses-by-category via the platform Ledger connection."""

    tool = "quickbooks"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        # api_key is accepted for the shared constructor contract and
        # ignored: the platform key in settings authenticates to Ledger.
        super().__init__()
        self._company_id = company_id

    @staticmethod
    def _headers() -> dict:
        if not settings.ainative_api_key:
            raise ValueError("No platform AINative API key configured for the Ledger connection")
        return {"X-API-Key": settings.ainative_api_key, "Accept": "application/json"}

    async def _get_breakdown(self) -> list[dict]:
        headers = self._headers()
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(f"{_base_url()}{_PATH}", params=_PARAMS, headers=headers)
        resp.raise_for_status()
        return resp.json().get("data", []) or []

    async def test_connection(self) -> bool:
        try:
            await self._get_breakdown()
            return True
        except (ValueError, httpx.HTTPError):
            return False

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        for item in await self._get_breakdown():
            category_id = item.get("category_id")
            external_id = f"{category_id}:{item.get('period_id')}"
            row = {
                "record_type": "expense",
                "external_id": external_id,
                "category": item.get("category_name"),
                "amount": item.get("expense_amount"),
                "transaction_count": item.get("transaction_count"),
                "period_id": item.get("period_id"),
            }
            if self._company_id is not None:
                upsert_record(self._company_id, self.tool, "expense", external_id, row)
            yield row
