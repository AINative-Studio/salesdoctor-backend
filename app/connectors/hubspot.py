"""SD-13: As a company, I want a HubSpot connector, so that leads, deals
and meetings flow in.

Per the gap analysis (docs/gap-analysis.md, SD-13 row): "Build new. None
found (HubSpot grep hits elsewhere were unrelated false positives)." No
sibling repo has a HubSpot client to reuse — this is the one connector
the PRD itself calls out as built fresh (docs/backlog.md line 23). This
module implements the SD-11 BaseConnector contract for HubSpot's own
read-only CRM API; nothing here is adapted from another repo.

Read-only by design (AC + DoD "Read-only connectors"): every HubSpot call
this connector makes is a GET against the CRM v3 objects API — contacts
(leads), deals and meetings. Nothing here creates, updates or deletes
anything in HubSpot.

Deal stages are stored verbatim under HubSpot's own `dealstage` property
value (AC: "Deal stages are saved with their original IDs") — never
translated, renamed or mapped to an internal enum. Any normalization to a
standard stage set is SD-14's job, not this connector's.

Idempotent reruns (AC: "A rerun does not create duplicates") are handled
by upserting each row into app/stores/crm_records.py keyed by HubSpot's
own object id — a rerun with the same upstream id overwrites that row in
place instead of appending a second copy.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.hubapi.com"
_TIMEOUT_SECONDS = 10.0


@register_connector
class HubSpotConnector(BaseConnector):
    """Read-only HubSpot connector: leads (contacts), deals and meetings."""

    tool = "hubspot"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}

    async def test_connection(self) -> bool:
        """A key that can read one page of contacts counts as reachable.
        No key configured is always unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/crm/v3/objects/contacts",
                    headers=self._headers(),
                    params={"limit": 1},
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def _get_page(self, client: httpx.AsyncClient, object_type: str) -> list[dict]:
        resp = await client.get(
            f"{_BASE_URL}/crm/v3/objects/{object_type}",
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json().get("results", [])

    def _store(self, record_type: str, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, record_type, external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No HubSpot API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            for contact in await self._get_page(client, "contacts"):
                props = contact.get("properties", {})
                row = {
                    "record_type": "lead",
                    "external_id": contact["id"],
                    "email": props.get("email"),
                    "first_name": props.get("firstname"),
                }
                self._store("lead", contact["id"], row)
                yield row

            for deal in await self._get_page(client, "deals"):
                props = deal.get("properties", {})
                row = {
                    "record_type": "deal",
                    "external_id": deal["id"],
                    "name": props.get("dealname"),
                    # Original HubSpot dealstage id, preserved verbatim.
                    "stage_id": props.get("dealstage"),
                    "amount": props.get("amount"),
                }
                self._store("deal", deal["id"], row)
                yield row

            for meeting in await self._get_page(client, "meetings"):
                props = meeting.get("properties", {})
                row = {
                    "record_type": "meeting",
                    "external_id": meeting["id"],
                    "title": props.get("hs_meeting_title"),
                }
                self._store("meeting", meeting["id"], row)
                yield row
