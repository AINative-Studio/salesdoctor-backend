"""SD-95: As a company, I want Fathom connected, so that call data works
for Fathom users.

Per the gap analysis (docs/gap-analysis.md, SD-95 row): "Build new. None
found. Same dependency as SD-67." SD-67's own sizing note ("Depends on
SD-16's contract shape being genuinely generic across vendors") is
resolved by the same precedent that resolved it for Gong: by the time
this connector was built, 14+ connectors (HubSpot, Stripe, Salesforce,
Pipedrive, Attio, Zendesk, Intercom, ServiceOS, ZeroPipeline,
ZeroInvoice, Linear, ClickUp, Mercury, Slack, Gong) already subclassed
`BaseConnector` (app/connectors/base.py) successfully, which is itself
the proof the contract is generic across vendors. This module follows
the exact same shape as SD-67's GongConnector (app/connectors/gong.py):
a per-company credential handed in by the router
(app/routers/connections.py) from SD-08's credential vault, plain
`httpx` against the real REST API, rows upserted into
app/stores/crm_records.py keyed by Fathom's own meeting id.

Fathom's own Meetings API (`GET /external/v1/meetings`) is read-only and
returns meeting metadata including a direct recording/share link
(`share_url`) and title -- exactly the "call links and summaries" shape
the AC asks for. Auth is a bearer-style API key (the saved credential
string is used directly as a Bearer token), matching the single
pasted-string shape every other connector in this contract uses via
SD-08's one-field credential vault.

Read-only by design (AC + DoD "Read-only connectors"): the only call
this connector makes is a GET against /external/v1/meetings. Nothing
here creates, updates or deletes a meeting.

This connector does not store meeting invitee/attendee details. A full
Fathom meeting payload carries an `invitees` list (participant names and
email addresses) -- not required by the AC, which asks only for "call
links and summaries" -- so only meeting-level fields (id, share_url,
title, created_at, duration, meeting_type) are ever extracted into a
stored row, same minimize-before-store discipline as GongConnector's
"no call-participant details" handling.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of call data -- it only reads and yields a
minimized Fathom meeting shape, same as the other connectors in this
contract.

Known remaining blocker for a *live* sync (not for this implementation):
no live Fathom credential currently exists, so a company still needs a
real API key from Fathom to actually reach api.fathom.ai -- the same
shape as SD-67's own "Gong itself still needs a real OAuth/API
credential" gap, and before that SD-09's Google OAuth gap. That is an
operational prerequisite for a company to use this connector, tracked
separately; it does not block building or testing the connector itself,
which (like every other tool in this contract) takes its credential
through SD-08's existing pasted-key flow and needs no new OAuth plumbing
to ship.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_TIMEOUT_SECONDS = 10.0
_BASE_URL = "https://api.fathom.ai"

#: Allow-list of meeting fields that carry no invitee/attendee identity.
#: Anything not in this list (invitees, ...) is never read into a
#: stored/yielded row.
_SAFE_MEETING_FIELDS = ("created_at", "duration", "meeting_type")


@register_connector
class FathomConnector(BaseConnector):
    """Read-only Fathom connector: call links and summaries per account,
    no meeting-invitee details stored.
    """

    tool = "fathom"

    def __init__(
        self,
        api_key: Optional[str] = None,
        company_id: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _headers(self) -> dict:
        # Fathom bearer-token auth: the saved credential string is used
        # directly as a Bearer token, same shape as GongConnector.
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }

    async def test_connection(self) -> bool:
        """A token that can read one page of meetings counts as
        reachable. No key configured is always unreachable, never a
        crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/external/v1/meetings",
                    headers=self._headers(),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def _minimize(self, meeting: dict) -> dict:
        """Strip a raw Fathom meeting down to the call-level link/summary
        and plain timing fields the AC asks for -- never
        invitee/attendee details.
        """
        row = {
            "record_type": "call",
            "external_id": str(meeting["id"]),
            "call_url": meeting.get("share_url"),
            "summary": meeting.get("title"),
        }
        for field in _SAFE_MEETING_FIELDS:
            if field in meeting:
                row[field] = meeting[field]
        return row

    def _store(self, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, "call", external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No Fathom API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                f"{_BASE_URL}/external/v1/meetings",
                headers=self._headers(),
            )
            resp.raise_for_status()
            meetings = resp.json().get("items", [])

            for meeting in meetings:
                row = self._minimize(meeting)
                self._store(row["external_id"], row)
                yield row
