"""SD-66: As a company, I want Salesforce connected, so that companies on
Salesforce are covered.

Per this story's "Code to reuse" note: "Build new. None found." A grep of
every sibling repo (core, smb-dash, ledger, ZeroPipeline, service-os) turns
up only marketing/docs mentions of Salesforce as a competitor product --
no Salesforce API client to adapt. This module implements the SD-11
BaseConnector contract for Salesforce's own read-only REST/SOQL query API,
same shape as SD-13's HubSpotConnector and SD-15's StripeConnector.

AC: "It returns the same funnel data as HubSpot through the shared
connector contract, read-only." app.metrics.funnel.calculate_funnel takes
plain deal row dicts (record_type/external_id/stage_id/amount) with no
knowledge of which tool produced them -- this connector only has to put
rows of that same shape into app/stores/crm_records.py (SD-13's store) for
the existing funnel endpoint (app/routers/metrics_funnel.py) to work
unchanged. No new funnel code is added or needed for this story.

Read-only by design (AC + DoD "Read-only connectors"): every Salesforce
call this connector makes is a GET against the REST API's SOQL query
endpoint (/services/data/vNN.N/query) -- leads, opportunities (deals) and
events (meetings). Nothing here creates, updates or deletes anything in
Salesforce.

Opportunity stages are stored verbatim under Salesforce's own `StageName`
value, mapped to this repo's `stage_id` field exactly as HubSpot's raw
`dealstage` is -- never translated, renamed or mapped to an internal enum
here. Any normalization to a standard stage set is SD-14's cleaning-rule
engine's job, not this connector's, same division of labor as HubSpot.

Credential shape: unlike HubSpot/Stripe's single bearer token, a
Salesforce REST client needs both an access token and the org's own
instance URL (there is no fixed base URL across orgs). SD-08's credential
vault stores one pasted string per (company, tool) -- so the one field is
overloaded as "<instance_url>|<access_token>", the same pattern a company
would paste from a Salesforce connected-app's OAuth response. A value with
no "|" separator is treated as misconfigured and fails safe (AC: read-only
drill-down still never crashes on a bad credential).

Idempotent reruns (AC: "A rerun does not create duplicates") use the same
mechanism as HubSpotConnector/StripeConnector: each row is upserted into
app/stores/crm_records.py keyed by Salesforce's own record id, so a rerun
with the same upstream id overwrites that row in place instead of
appending a second copy.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional
from urllib.parse import quote

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_API_VERSION = "v59.0"
_TIMEOUT_SECONDS = 10.0

_LEAD_SOQL = "SELECT Id, Email, FirstName FROM Lead"
_OPPORTUNITY_SOQL = "SELECT Id, Name, StageName, Amount FROM Opportunity"
_EVENT_SOQL = "SELECT Id, Subject FROM Event"


@register_connector
class SalesforceConnector(BaseConnector):
    """Read-only Salesforce connector: leads, opportunities (deals) and
    events (meetings) -- same record shape HubSpotConnector produces, so
    the shared funnel calculation works unchanged across both tools.
    """

    tool = "salesforce"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._credential = api_key
        self._company_id = company_id

    def _parse_credential(self) -> tuple[str, str]:
        """Split the vault's single pasted string into (instance_url,
        access_token). Raises ValueError on anything missing or malformed
        so a caller never issues a request with half a credential.
        """
        if not self._credential:
            raise ValueError("No Salesforce credential configured for this company")
        if "|" not in self._credential:
            raise ValueError(
                "Salesforce credential must be '<instance_url>|<access_token>'; "
                "refusing to use a malformed credential"
            )
        instance_url, access_token = self._credential.split("|", 1)
        if not instance_url or not access_token:
            raise ValueError("Salesforce credential is missing an instance URL or access token")
        return instance_url.rstrip("/"), access_token

    def _headers(self, access_token: str) -> dict:
        return {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}

    def _query_url(self, instance_url: str, soql: str) -> str:
        return f"{instance_url}/services/data/{_API_VERSION}/query?q={quote(soql)}"

    async def test_connection(self) -> bool:
        """A credential that can read one Lead row counts as reachable. No
        credential, or a malformed one, is always unreachable, never a
        crash.
        """
        try:
            instance_url, access_token = self._parse_credential()
        except ValueError:
            return False

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    self._query_url(instance_url, _LEAD_SOQL + " LIMIT 1"),
                    headers=self._headers(access_token),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def _run_query(self, client: httpx.AsyncClient, instance_url: str, access_token: str, soql: str) -> list[dict]:
        resp = await client.get(
            self._query_url(instance_url, soql),
            headers=self._headers(access_token),
        )
        resp.raise_for_status()
        return resp.json().get("records", [])

    def _store(self, record_type: str, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, record_type, external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        instance_url, access_token = self._parse_credential()

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            for lead in await self._run_query(client, instance_url, access_token, _LEAD_SOQL):
                row = {
                    "record_type": "lead",
                    "external_id": lead["Id"],
                    "email": lead.get("Email"),
                    "first_name": lead.get("FirstName"),
                }
                self._store("lead", lead["Id"], row)
                yield row

            for opportunity in await self._run_query(client, instance_url, access_token, _OPPORTUNITY_SOQL):
                row = {
                    "record_type": "deal",
                    "external_id": opportunity["Id"],
                    "name": opportunity.get("Name"),
                    # Original Salesforce StageName, preserved verbatim --
                    # same contract as HubSpot's raw dealstage id.
                    "stage_id": opportunity.get("StageName"),
                    "amount": opportunity.get("Amount"),
                }
                self._store("deal", opportunity["Id"], row)
                yield row

            for event in await self._run_query(client, instance_url, access_token, _EVENT_SOQL):
                row = {
                    "record_type": "meeting",
                    "external_id": event["Id"],
                    "title": event.get("Subject"),
                }
                self._store("meeting", event["Id"], row)
                yield row
