"""SD-68: As a company, I want a QuickBooks connector, so that expenses by
category show.

AC: "A sync reads expenses by category, read-only, using the platform
Ledger connection."

Read-only: only GET requests to QuickBooks Online's query endpoint are ever
made. Expenses are `Purchase` transactions; each account-based line becomes
one stored row carrying its category (the line's account name) and amount,
upserted by `<purchase id>:<line id>` so a rerun overwrites in place.

Credential shape: SD-08's vault holds one string per tool, so the
QuickBooks credential is a JSON object `{"realm_id": ..., "access_token":
...}`. Real calls stay blocked until the Intuit app leaves Development keys
(core#7624); nothing here changes that.

DoD: "No AI arithmetic" -- amounts are read and stored as Intuit returns
them; nothing is summed or transformed here.
"""
from __future__ import annotations

import json
from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://quickbooks.api.intuit.com/v3/company"
_TIMEOUT_SECONDS = 20.0
_PAGE_SIZE = 1000
_MINOR_VERSION = "70"


@register_connector
class QuickBooksConnector(BaseConnector):
    """Read-only QuickBooks Online connector: expenses by category."""

    tool = "quickbooks"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _credentials(self) -> tuple[str, str]:
        """Return (realm_id, access_token), refusing to proceed without a
        well-formed credential so no Intuit call is ever made blind."""
        if not self._api_key:
            raise ValueError("No QuickBooks credential configured for this company")
        try:
            parsed = json.loads(self._api_key)
            realm_id = str(parsed["realm_id"])
            token = str(parsed["access_token"])
        except (ValueError, KeyError, TypeError):
            raise ValueError("QuickBooks credential must be JSON with realm_id and access_token")
        if not realm_id or not token:
            raise ValueError("QuickBooks credential must be JSON with realm_id and access_token")
        return realm_id, token

    @staticmethod
    def _headers(token: str) -> dict:
        return {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    async def test_connection(self) -> bool:
        try:
            realm_id, token = self._credentials()
        except ValueError:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/{realm_id}/query",
                    params={"query": "select * from CompanyInfo", "minorversion": _MINOR_VERSION},
                    headers=self._headers(token),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def _store(self, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, "expense", external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        realm_id, token = self._credentials()
        start = 1
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            while True:
                resp = await client.get(
                    f"{_BASE_URL}/{realm_id}/query",
                    params={
                        "query": f"select * from Purchase STARTPOSITION {start} MAXRESULTS {_PAGE_SIZE}",
                        "minorversion": _MINOR_VERSION,
                    },
                    headers=self._headers(token),
                )
                resp.raise_for_status()
                purchases = (resp.json().get("QueryResponse") or {}).get("Purchase", []) or []
                for purchase in purchases:
                    for line in purchase.get("Line", []) or []:
                        detail = line.get("AccountBasedExpenseLineDetail")
                        if not detail:
                            continue
                        external_id = f"{purchase.get('Id')}:{line.get('Id')}"
                        row = {
                            "record_type": "expense",
                            "external_id": external_id,
                            "category": (detail.get("AccountRef") or {}).get("name"),
                            "amount": line.get("Amount"),
                            "date": purchase.get("TxnDate"),
                        }
                        self._store(external_id, row)
                        yield row
                if len(purchases) < _PAGE_SIZE:
                    break
                start += _PAGE_SIZE
