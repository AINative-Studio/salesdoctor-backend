"""SD-86: As a company, I want a ZeroBooks connector, so that expenses by
category flow in.

AC: "Expenses by category are read through its own API, read-only."

Reads `GET {ZEROBOOKS_BASE_URL}/api/v1/expenses` (paginated). ZeroBooks accepts
an AINative API key (X-API-Key) and resolves the organization server-side, so
no ZeroBooks-specific credential lives here. Same pattern as quickbooks.py.

Read-only: GET only. No AI arithmetic: amounts and categories are stored
exactly as ZeroBooks returns them; grouping by category is left to the
metrics layer.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.config import settings
from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_TIMEOUT_SECONDS = 15.0
_PATH = "/api/v1/expenses"
_PAGE_SIZE = 100
_MAX_PAGES = 500  # hard stop against a runaway pagination loop


@register_connector
class ZeroBooksConnector(BaseConnector):
    """Read-only expenses (with category) from ZeroBooks."""

    tool = "zerobooks"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._company_id = company_id

    @staticmethod
    def _headers() -> dict:
        if not settings.ainative_api_key:
            raise ValueError("No platform AINative API key configured for ZeroBooks")
        return {"X-API-Key": settings.ainative_api_key, "Accept": "application/json"}

    async def _pages(self) -> AsyncGenerator[list, None]:
        headers = self._headers()
        url = f"{settings.zerobooks_base_url.rstrip('/')}{_PATH}"
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            page = 1
            while page <= _MAX_PAGES:
                resp = await client.get(
                    url, params={"page": page, "limit": _PAGE_SIZE}, headers=headers
                )
                resp.raise_for_status()
                body = resp.json()
                yield body.get("data", []) or []
                total_pages = (body.get("pagination") or {}).get("totalPages") or 1
                if page >= total_pages:
                    return
                page += 1

    async def test_connection(self) -> bool:
        try:
            async for _ in self._pages():
                break
            return True
        except (ValueError, httpx.HTTPError):
            return False

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        async for items in self._pages():
            for item in items:
                external_id = str(item.get("id"))
                row = {
                    "record_type": "expense",
                    "external_id": external_id,
                    "expense_number": item.get("expense_number"),
                    "title": item.get("title"),
                    "category": item.get("category"),
                    "amount": item.get("amount"),
                    "currency": item.get("currency"),
                    "expense_date": item.get("expense_date"),
                    "status": item.get("status"),
                }
                if self._company_id is not None:
                    upsert_record(self._company_id, self.tool, "expense", external_id, row)
                yield row
