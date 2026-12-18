"""SD-67: As a company, I want Gong connected, so that call data works
for Gong users.

Per the gap analysis (docs/gap-analysis.md, SD-67 row): "Build new. None
found." The row's own sizing note ("Depends on SD-16's contract shape
being genuinely generic across vendors") predates this implementation --
by the time this connector was built, 14+ connectors (HubSpot, Stripe,
Salesforce, Pipedrive, Attio, Zendesk, Intercom, ServiceOS,
ZeroPipeline, ZeroInvoice, Linear, ClickUp, Mercury, Slack) already
subclassed `BaseConnector` (app/connectors/base.py) successfully, which
is itself the proof the contract is generic across vendors. This module
follows the exact same shape as SD-65's ZendeskConnector and SD-92's
IntercomConnector: a per-company credential handed in by the router
(app/routers/connections.py) from SD-08's credential vault, plain
`httpx` against the real REST API, rows upserted into
app/stores/crm_records.py keyed by Gong's own call id.

Gong's own Calls API (`GET /v2/calls`) is read-only and returns call
metadata including a direct call link (`url`) and title -- exactly the
"call links and summaries" shape the AC asks for. Auth is a Bearer
access token (Gong supports both Basic key/secret and OAuth bearer
tokens; this connector takes the bearer-token form, matching the single
pasted-string shape every other connector in this contract uses via
SD-08's one-field credential vault).

Read-only by design (AC + DoD "Read-only connectors"): the only call
this connector makes is a GET against /v2/calls. Nothing here creates,
updates or deletes a call.

This connector does not store call participant/party details. A full
Gong call payload carries a `parties` list (participant names and email
addresses) -- not required by the AC, which asks only for "call links
and summaries" -- so only call-level fields (id, url, title/summary,
started, duration, direction) are ever extracted into a stored row,
same minimize-before-store discipline as SD-65/SD-92's "no customer
user details" handling.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of call data -- it only reads and yields a
minimized Gong call shape, same as the other connectors in this
contract.

Known remaining blocker for a *live* sync (not for this implementation):
Gong itself still needs a real OAuth/API credential from the company to
actually reach api.gong.io -- the same shape as SD-09's Google OAuth
gap. That is an operational prerequisite for a company to use this
connector, tracked separately; it does not block building the connector
itself, which (like every other tool in this contract) takes its
credential through SD-08's existing pasted-key flow and needs no new
OAuth plumbing to ship.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_TIMEOUT_SECONDS = 10.0
_BASE_URL = "https://api.gong.io"

#: Allow-list of call fields that carry no participant/party identity.
#: Anything not in this list (parties, ...) is never read into a
#: stored/yielded row.
_SAFE_CALL_FIELDS = ("started", "duration", "direction")


@register_connector
class GongConnector(BaseConnector):
    """Read-only Gong connector: call links and summaries per account,
    no call-participant details stored.
    """

    tool = "gong"

    def __init__(
        self,
        api_key: Optional[str] = None,
        company_id: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _headers(self) -> dict:
        # Gong bearer-token auth: the saved credential string is used
        # directly as a Bearer token, same shape as IntercomConnector.
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }

    async def test_connection(self) -> bool:
        """A token that can read one page of calls counts as reachable.
        No key configured is always unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/v2/calls",
                    headers=self._headers(),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def _minimize(self, call: dict) -> dict:
        """Strip a raw Gong call down to the call-level link/summary and
        plain timing fields the AC asks for -- never participant/party
        details.
        """
        row = {
            "record_type": "call",
            "external_id": str(call["id"]),
            "call_url": call.get("url"),
            "summary": call.get("title"),
        }
        for field in _SAFE_CALL_FIELDS:
            if field in call:
                row[field] = call[field]
        return row

    def _store(self, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, "call", external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No Gong API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                f"{_BASE_URL}/v2/calls",
                headers=self._headers(),
            )
            resp.raise_for_status()
            calls = resp.json().get("calls", [])

            for call in calls:
                row = self._minimize(call)
                self._store(row["external_id"], row)
                yield row
