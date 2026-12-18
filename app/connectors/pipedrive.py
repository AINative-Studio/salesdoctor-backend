"""SD-93: As a company, I want Pipedrive connected, so that companies on
Pipedrive are covered.

Per this story's "Code to reuse" note: "Build new. None found. Same shape
as SD-66 once its pattern exists." A grep of every sibling repo (core,
smb-dash, ledger, ZeroPipeline, service-os) turns up only marketing/docs
mentions of Pipedrive as a competitor product -- no Pipedrive API client
to adapt. This module implements the SD-11 BaseConnector contract for
Pipedrive's own read-only REST API, same shape as SD-13's HubSpotConnector
and SD-66's SalesforceConnector.

AC: "It returns the same funnel data as HubSpot through the shared
connector contract, read-only." app.metrics.funnel.calculate_funnel takes
plain deal row dicts (record_type/external_id/stage_id/amount) with no
knowledge of which tool produced them -- this connector only has to put
rows of that same shape into app/stores/crm_records.py (SD-13's store) for
the existing funnel endpoint (app/routers/metrics_funnel.py) to work
unchanged. No new funnel code is added or needed for this story.

Read-only by design (AC + DoD "Read-only connectors"): every Pipedrive
call this connector makes is a GET against the REST v1 API -- persons
(leads), deals and activities (meetings). Nothing here creates, updates or
deletes anything in Pipedrive.

Deal stages are stored verbatim under Pipedrive's own numeric `stage_id`
value (stringified), mapped to this repo's `stage_id` field exactly as
HubSpot's raw `dealstage` is -- never translated, renamed or mapped to an
internal enum here. Any normalization to a standard stage set is SD-14's
cleaning-rule engine's job, not this connector's, same division of labor
as HubSpot/Salesforce.

Credential shape: Pipedrive's REST API authenticates with a single
personal API token passed as an `api_token` query-string parameter (no
separate instance URL or Basic-auth encoding needed, unlike Salesforce or
Zendesk) -- so the vault's one saved string is used exactly as pasted,
same one-field shape as HubSpot/Stripe's bearer token.

Idempotent reruns (AC: "A rerun does not create duplicates") use the same
mechanism as every other connector in this contract: each row is upserted
into app/stores/crm_records.py keyed by Pipedrive's own record id, so a
rerun with the same upstream id overwrites that row in place instead of
appending a second copy.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.pipedrive.com/v1"
_TIMEOUT_SECONDS = 10.0


@register_connector
class PipedriveConnector(BaseConnector):
    """Read-only Pipedrive connector: leads (persons), deals and meetings
    (activities) -- same record shape HubSpotConnector produces, so the
    shared funnel calculation works unchanged across both tools.
    """

    tool = "pipedrive"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _params(self) -> dict:
        return {"api_token": self._api_key}

    async def test_connection(self) -> bool:
        """A token that can read one page of persons counts as reachable.
        No token configured is always unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/persons",
                    params=self._params(),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def _get_page(self, client: httpx.AsyncClient, object_type: str) -> list[dict]:
        resp = await client.get(
            f"{_BASE_URL}/{object_type}",
            params=self._params(),
        )
        resp.raise_for_status()
        return resp.json().get("data") or []

    def _store(self, record_type: str, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, record_type, external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No Pipedrive API token configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            for person in await self._get_page(client, "persons"):
                emails = person.get("email") or []
                row = {
                    "record_type": "lead",
                    "external_id": str(person["id"]),
                    "email": emails[0].get("value") if emails else None,
                    "first_name": person.get("first_name"),
                }
                self._store("lead", str(person["id"]), row)
                yield row

            for deal in await self._get_page(client, "deals"):
                row = {
                    "record_type": "deal",
                    "external_id": str(deal["id"]),
                    "name": deal.get("title"),
                    # Original Pipedrive stage_id, preserved verbatim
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
                    "title": activity.get("subject"),
                }
                self._store("meeting", str(activity["id"]), row)
                yield row
