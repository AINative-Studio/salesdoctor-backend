"""SD-94: As a company, I want Attio connected, so that companies on
Attio are covered.

Per this story's "Code to reuse" note: "Build new. None found. Same
dependency as SD-66/93" -- i.e. this connector only becomes buildable
once SD-13's (HubSpot) shared connector contract and SD-66's
(Salesforce) concrete pattern for a second CRM exist. Both already exist
on main, so this story's own dependency is resolved; per
docs/gap-analysis.md's SD-94 row ("2pt looks right once SD-66's pattern
exists") no split is needed. A grep of every sibling repo (core,
smb-dash, ledger, ZeroPipeline, service-os) for an Attio API client turns
up only marketing/competitive-comparison docs (ZeroPipeline's own
"zeropipeline-vs-attio" pages) -- nothing to reuse as a client.

This module implements the SD-11 BaseConnector contract for Attio's own
read-only REST API, same shape as SD-13's HubSpotConnector and SD-66's
SalesforceConnector.

AC: "It returns the same funnel data as HubSpot through the shared
connector contract, read-only." app.metrics.funnel.calculate_funnel takes
plain deal row dicts (record_type/external_id/stage_id/amount) with no
knowledge of which tool produced them -- this connector only has to put
rows of that same shape into app/stores/crm_records.py (SD-13's store)
for the existing funnel endpoint (app/routers/metrics_funnel.py) to work
unchanged. No new funnel code is added or needed for this story.

Read-only by design (AC + DoD "Read-only connectors"): Attio's records
API has no GET list endpoint -- every list read is a POST against
`/v2/objects/{object}/records/query`, Attio's own documented shape for a
filtered read. This connector calls that query endpoint with an empty
filter (list everything) and nothing else; it never calls any Attio
create/update/assert (PUT) or delete endpoint.

Attio's three standard objects line up with HubSpot's three record types
used here: `people` -> lead, `deals` -> deal, `meetings` -> meeting (a
workspace with the calls/meetings module enabled). A deal's stage lives
at `values.stage[0].status.title` and is stored verbatim as `stage_id`,
same division of labor as HubSpot's raw `dealstage` and Salesforce's raw
`StageName` -- normalization to a standard stage set is SD-14's cleaning
engine's job, not this connector's.

Idempotent reruns (AC: "A rerun does not create duplicates") use the same
mechanism as HubSpotConnector/SalesforceConnector: each row is upserted
into app/stores/crm_records.py keyed by Attio's own record id, so a rerun
with the same upstream id overwrites that row in place instead of
appending a second copy.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.attio.com"
_TIMEOUT_SECONDS = 10.0


def _first_value(values: dict, attribute: str) -> Optional[dict]:
    """Attio stores every attribute as a list of value entries (history of
    values over time); the first entry is the current value. Returns None
    when the attribute is absent rather than raising, so a record missing
    an optional attribute never crashes the sync.
    """
    entries = values.get(attribute) or []
    return entries[0] if entries else None


@register_connector
class AttioConnector(BaseConnector):
    """Read-only Attio connector: people (leads), deals and meetings."""

    tool = "attio"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}

    def _query_url(self, object_slug: str) -> str:
        return f"{_BASE_URL}/v2/objects/{object_slug}/records/query"

    async def test_connection(self) -> bool:
        """A key that can read one page of people counts as reachable. No
        key configured is always unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.post(
                    self._query_url("people"),
                    headers=self._headers(),
                    json={},
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def _query_records(self, client: httpx.AsyncClient, object_slug: str) -> list[dict]:
        resp = await client.post(
            self._query_url(object_slug),
            headers=self._headers(),
            json={},
        )
        resp.raise_for_status()
        return resp.json().get("data", [])

    def _store(self, record_type: str, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, record_type, external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No Attio API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            for person in await self._query_records(client, "people"):
                record_id = person["id"]["record_id"]
                values = person.get("values", {})
                email_entry = _first_value(values, "email_addresses") or {}
                name_entry = _first_value(values, "name") or {}
                row = {
                    "record_type": "lead",
                    "external_id": record_id,
                    "email": email_entry.get("email_address"),
                    "first_name": name_entry.get("first_name"),
                }
                self._store("lead", record_id, row)
                yield row

            for deal in await self._query_records(client, "deals"):
                record_id = deal["id"]["record_id"]
                values = deal.get("values", {})
                name_entry = _first_value(values, "name") or {}
                stage_entry = _first_value(values, "stage") or {}
                value_entry = _first_value(values, "value") or {}
                row = {
                    "record_type": "deal",
                    "external_id": record_id,
                    "name": name_entry.get("value"),
                    # Original Attio stage status title, preserved
                    # verbatim -- same contract as HubSpot's raw
                    # dealstage id and Salesforce's raw StageName.
                    "stage_id": (stage_entry.get("status") or {}).get("title"),
                    "amount": value_entry.get("currency_value"),
                }
                self._store("deal", record_id, row)
                yield row

            for meeting in await self._query_records(client, "meetings"):
                record_id = meeting["id"]["record_id"]
                values = meeting.get("values", {})
                title_entry = _first_value(values, "title") or {}
                row = {
                    "record_type": "meeting",
                    "external_id": record_id,
                    "title": title_entry.get("value"),
                }
                self._store("meeting", record_id, row)
                yield row
