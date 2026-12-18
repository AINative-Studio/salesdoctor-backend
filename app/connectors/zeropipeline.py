"""SD-85: As a company, I want a ZeroPipeline connector, so that companies
on AINative's CRM are covered.

Per this story's "Code to reuse" note (docs/gap-analysis.md, SD-85 row):
ZeroPipeline's deal/pipeline API
(/Users/aideveloper/ZeroPipeline/app/routers/deals.py,
app/services/deal_service.py, app/schemas/deal.py) is real, working,
role-gated, idempotent and audited. This module implements the SD-11
BaseConnector contract against that real API, same shape as SD-13's
HubSpotConnector, SD-66's SalesforceConnector and SD-93's
PipedriveConnector.

Read-only by design (AC + DoD "Read-only connectors") -- and this is the
one connector in the contract where that has to be enforced here rather
than assumed: ZeroPipeline's own API is read-write (POST /deals plus
PATCH/DELETE exist, per app/routers/deals.py's create_deal/update_deal/
delete_deal routes). This connector never calls any of those -- it only
ever issues GET requests against /deals and /activities. There is no
mutating method anywhere in this module, by construction, not by
discipline alone.

Deal stages are stored verbatim under ZeroPipeline's own `stage_id` value
(a UUID, not a string label), mapped to this repo's `stage_id` field
exactly as HubSpot's raw `dealstage` is -- never translated, renamed or
mapped to an internal enum here. Any normalization to a standard stage
set is SD-14's cleaning-rule engine's job, not this connector's, same
division of labor as every other connector in this contract.

Credential shape: ZeroPipeline authenticates with a single bearer token
(an AINative API key or ZeroPipeline access token), same one-field shape
as HubSpot/Stripe -- the vault's one saved string is sent exactly as
pasted in an `Authorization: Bearer <token>` header.

Idempotent reruns (AC: "A rerun does not create duplicates") use the same
mechanism as every other connector in this contract: each row is upserted
into app/stores/crm_records.py keyed by ZeroPipeline's own record id, so
a rerun with the same upstream id overwrites that row in place instead of
appending a second copy.

ZeroPipeline has no separate "meetings" object -- its activity log
(app/routers/activities.py, GET /activities) is the closest equivalent to
the "meeting" record_type every other connector in this contract
produces, so activities are mapped onto that record_type here.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.zeropipeline.ainative.studio"
_TIMEOUT_SECONDS = 10.0


@register_connector
class ZeroPipelineConnector(BaseConnector):
    """Read-only ZeroPipeline connector: deals and activities (meetings)
    -- same record shape HubSpotConnector produces, so the shared funnel
    calculation works unchanged across both tools.
    """

    tool = "zeropipeline"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}

    async def test_connection(self) -> bool:
        """A token that can read one page of deals counts as reachable.
        No token configured is always unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/deals",
                    headers=self._headers(),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def _get_page(self, client: httpx.AsyncClient, path: str) -> list[dict]:
        resp = await client.get(
            f"{_BASE_URL}/{path}",
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json().get("items") or []

    def _store(self, record_type: str, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, record_type, external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No ZeroPipeline API token configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            for deal in await self._get_page(client, "deals"):
                row = {
                    "record_type": "deal",
                    "external_id": str(deal["id"]),
                    "name": deal.get("name"),
                    # Original ZeroPipeline stage_id, preserved verbatim
                    # (stringified) -- same contract as HubSpot's raw
                    # dealstage id.
                    "stage_id": str(deal["stage_id"]) if deal.get("stage_id") is not None else None,
                    "amount": deal.get("value"),
                }
                self._store("deal", str(deal["id"]), row)
                yield row

            for activity in await self._get_page(client, "activities"):
                row = {
                    "record_type": "meeting",
                    "external_id": str(activity["id"]),
                    "title": activity.get("description"),
                }
                self._store("meeting", str(activity["id"]), row)
                yield row
