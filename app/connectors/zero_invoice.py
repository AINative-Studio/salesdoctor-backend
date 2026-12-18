"""SD-96: As a company, I want a ZeroInvoice connector, so that invoices
sent, paid and overdue flow in.

core's `integrations.py` (core/src/backend/app/api/v1/ledger/
integrations.py, per this story's "Code to reuse" note) confirms the real
shape to adapt: a generic connect/test/rotate/disconnect flow with
`zero_invoice` already in its `IntegrationType` enum. That connect/test/
disconnect plumbing is already covered as-is by this repo's own SD-08
credential vault and SD-11 connector contract (PUT/DELETE
/companies/{id}/connections/zero_invoice, POST .../sync) -- nothing from
core's router or service is imported here, since this repo already has
its own generic version of that exact flow. What's new here is the
invoice-specific data-shaping on top: reading sent/paid/overdue invoices
through ZeroInvoice's own REST API, through this repo's BaseConnector
contract (SD-11), following the same shape as SD-13's HubSpotConnector
and SD-15's StripeConnector -- a per-company bearer token handed in by
the router (app/routers/connections.py) from SD-08's credential vault,
plain `httpx` against the real REST API
(ZeroInvoice-main/backend/app/api/invoices.py: `GET /api/invoices/`
with a `status` filter whose real enum values include `sent`/`paid`, and
`GET /api/invoices/overdue`), rows upserted into
app/stores/crm_records.py keyed by ZeroInvoice's own invoice id.

AC: "Invoices sent, paid and overdue are read through its own API,
read-only." Every call this connector makes is a GET against ZeroInvoice's
own invoices API -- `/api/invoices/?status=sent`, `/api/invoices/?status=
paid` and `/api/invoices/overdue`. Nothing here creates, updates or
deletes an invoice.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of invoice amounts -- it only reads and yields
ZeroInvoice's own invoice fields (status, total_amount, balance_due) as
given, same as BaseConnector's own contract and the other connectors
built under it.

Idempotent reruns (same contract as HubSpot/Stripe/Zendesk) are handled
by upserting each row into app/stores/crm_records.py keyed by
ZeroInvoice's own invoice id -- a rerun with the same upstream id
overwrites that row in place instead of appending a second copy.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.zeroinvoice.com"
_TIMEOUT_SECONDS = 10.0

#: The only statuses this connector reads, per the AC. ZeroInvoice's own
#: InvoiceStatus enum also carries draft/partially_paid/pdf_failed, which
#: this story's AC does not ask for and this connector never reads.
_STATUSES_TO_SYNC = ("sent", "paid")


@register_connector
class ZeroInvoiceConnector(BaseConnector):
    """Read-only ZeroInvoice connector: invoices sent, paid and overdue."""

    tool = "zero_invoice"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _require_key(self) -> str:
        if not self._api_key:
            raise ValueError("No ZeroInvoice API key configured for this company")
        return self._api_key

    def _headers(self, api_key: str) -> dict:
        return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}

    async def test_connection(self) -> bool:
        """A key that can read one page of invoices counts as reachable.
        No key configured is always unreachable, never a crash.
        """
        try:
            api_key = self._require_key()
        except ValueError:
            return False

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/api/invoices/",
                    headers=self._headers(api_key),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def _list_by_status(self, client: httpx.AsyncClient, api_key: str, status: str) -> list[dict]:
        """GET one page of invoices filtered by status. Read-only: GET
        only, never any write verb."""
        resp = await client.get(
            f"{_BASE_URL}/api/invoices/",
            headers=self._headers(api_key),
            params={"status": status},
        )
        resp.raise_for_status()
        return resp.json().get("items", [])

    async def _list_overdue(self, client: httpx.AsyncClient, api_key: str) -> list[dict]:
        """GET the dedicated overdue-invoices endpoint. Read-only: GET
        only, never any write verb."""
        resp = await client.get(
            f"{_BASE_URL}/api/invoices/overdue",
            headers=self._headers(api_key),
        )
        resp.raise_for_status()
        return resp.json()

    def _store(self, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, "invoice", external_id, data)

    def _row(self, invoice: dict) -> dict:
        return {
            "record_type": "invoice",
            "external_id": str(invoice["id"]),
            "status": invoice.get("status"),
            "total_amount": invoice.get("total_amount"),
            "balance_due": invoice.get("balance_due"),
        }

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        api_key = self._require_key()

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            for status in _STATUSES_TO_SYNC:
                for invoice in await self._list_by_status(client, api_key, status):
                    row = self._row(invoice)
                    self._store(row["external_id"], row)
                    yield row

            for invoice in await self._list_overdue(client, api_key):
                row = self._row(invoice)
                self._store(row["external_id"], row)
                yield row
