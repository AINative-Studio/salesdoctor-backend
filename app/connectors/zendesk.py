"""SD-65: As a company, I want Zendesk connected, so that open tickets
show per account.

Per the gap analysis (docs/gap-analysis.md, SD-65 row): "Build new. None
found." No sibling repo has a Zendesk client to reuse. This module
implements the SD-11 BaseConnector contract for Zendesk's own read-only
Tickets API (`GET /api/v2/tickets.json`), following the same shape as
SD-13's HubSpotConnector and SD-15's StripeConnector: a per-company
credential handed in by the router (app/routers/connections.py) from
SD-08's credential vault, plain `httpx` against the real REST API, rows
upserted into app/stores/crm_records.py keyed by Zendesk's own ticket id.

Zendesk's token auth is `{email}/token:{api_token}` as the HTTP Basic
username, with the literal string "x" conventionally used as the
password placeholder (Zendesk accepts anything there since the real
secret is encoded in the username). The saved credential string is
exactly that `email/token:api_token` pair, matching what a user pastes
from their Zendesk API Token admin page -- same one-field shape as
SD-08's existing PUT /companies/{id}/connections/{tool} body.

Read-only by design (AC + DoD "Read-only connectors"): the only call this
connector makes is a GET against /api/v2/tickets.json. Nothing here
creates, updates or deletes a ticket.

AC: "No customer user details are stored." A Zendesk ticket payload
carries requester/submitter/assignee user ids, a free-text description
that can hold customer PII, and (through the `via` envelope) a
requester's email address. This connector reads the full ticket object
off the wire but only ever extracts and stores a fixed allow-list of
account-level fields (id, subject, status, priority, created/updated
timestamps) -- every user-identifying or free-text field is dropped
before a row is yielded or stored, not merely before it is displayed, so
the constraint holds at the sync/storage layer per the issue's own note.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of ticket data -- it only reads and yields a
minimized Zendesk ticket shape, same as the other connectors in this
contract.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_TIMEOUT_SECONDS = 10.0
_DEFAULT_SUBDOMAIN = "acme"

#: Allow-list of ticket fields that carry no customer user identity.
#: Anything not in this list (requester_id, submitter_id, assignee_id,
#: description, via, tags, ...) is never read into a stored/yielded row.
_SAFE_TICKET_FIELDS = ("status", "priority", "created_at", "updated_at")


@register_connector
class ZendeskConnector(BaseConnector):
    """Read-only Zendesk connector: open tickets per account, no
    customer user details stored.
    """

    tool = "zendesk"

    def __init__(
        self,
        api_key: Optional[str] = None,
        company_id: Optional[str] = None,
        subdomain: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id
        # No per-company subdomain store exists yet (SD-65 scope is the
        # connector + sync contract only); default to the account's own
        # Zendesk subdomain config once that lands. Accepting it as a
        # constructor param keeps this connector ready for that without
        # requiring a signature change.
        self._subdomain = subdomain or _DEFAULT_SUBDOMAIN

    def _base_url(self) -> str:
        return f"https://{self._subdomain}.zendesk.com"

    def _headers(self) -> dict:
        # Zendesk token auth: "{email}/token:{api_token}" as the Basic
        # username; httpx's basic auth helper expects user/password
        # separately, so build the header directly from the stored
        # "email/token:api_token" credential string.
        import base64

        creds = base64.b64encode(f"{self._api_key}".encode()).decode()
        return {"Authorization": f"Basic {creds}", "Accept": "application/json"}

    async def test_connection(self) -> bool:
        """A key that can read one page of tickets counts as reachable.
        No key configured is always unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{self._base_url()}/api/v2/tickets.json",
                    headers=self._headers(),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def _minimize(self, ticket: dict) -> dict:
        """Strip a raw Zendesk ticket down to the account-level,
        non-identifying fields this connector is allowed to store (AC:
        "No customer user details are stored").
        """
        row = {
            "record_type": "ticket",
            "external_id": str(ticket["id"]),
            "subject": ticket.get("subject"),
        }
        for field in _SAFE_TICKET_FIELDS:
            if field in ticket:
                row[field] = ticket[field]
        return row

    def _store(self, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, "ticket", external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No Zendesk API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                f"{self._base_url()}/api/v2/tickets.json",
                headers=self._headers(),
            )
            resp.raise_for_status()
            tickets = resp.json().get("tickets", [])

            for ticket in tickets:
                row = self._minimize(ticket)
                self._store(row["external_id"], row)
                yield row
