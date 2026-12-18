"""SD-87: As a company, I want a ServiceOS connector, so that open tickets
show per account.

Per the gap analysis (docs/gap-analysis.md, SD-87 row): "Reuse as is (read
paths only)" -- /Users/aideveloper/service-os/src/routes/tickets.routes.ts
and src/controllers/tickets.controller.ts carry a real, documented
`GET /api/tickets`, org-scoped (via an `x-org-id` header) and paginated
(`limit`/`offset` query params, with the controller itself capping
`limit` at 100). service-os is Node/TS -- per the issue's own note this is
an HTTP client integration, not a code port, so this module is a thin
`httpx` client against that real endpoint, following the exact shape of
SD-65's ZendeskConnector and SD-92's IntercomConnector: a per-company
credential handed in by the router (app/routers/connections.py) from
SD-08's credential vault, rows upserted into app/stores/crm_records.py
keyed by ServiceOS's own ticket id.

Read-only by design (AC + DoD "Read-only connectors"): the only call this
connector makes is a GET against /api/tickets. Nothing here creates,
updates or deletes a ticket -- service-os's own POST/PATCH ticket routes
are never called.

Same PII-minimization discipline as every other connector in this
contract: a ServiceOS ticket payload (per tickets.controller.ts's
`createTicket`/`listTickets` shape) carries a `customer_id` and a
free-text `description` -- both customer-identifying. Neither is read
into a stored/yielded row -- only a fixed allow-list of account-level
ticket fields (id, title, status, priority, created/updated timestamps)
is kept, same allow-list shape as SD-65/SD-92.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of ticket data -- it only reads and yields a
minimized ServiceOS ticket shape, same as the other connectors in this
contract.

`org_id`: service-os scopes every request by organization via the
`x-org-id` header (tickets.routes.ts). No per-company ServiceOS org-id
store exists yet (same situation SD-65 hit with Zendesk's subdomain) --
accepting it as a constructor param keeps this connector ready for that
once a dedicated store lands, without requiring a signature change.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.service-os.com"
_TIMEOUT_SECONDS = 10.0
_PAGE_LIMIT = 100  # matches tickets.controller.ts's own cap on `limit`
_DEFAULT_ORG_ID = "default"

#: Allow-list of ticket fields that carry no customer identity.
#: Anything not in this list (customer_id, description, queue_id,
#: team_id, assignee_user_id, tags, ...) is never read into a
#: stored/yielded row.
_SAFE_TICKET_FIELDS = ("status", "priority", "created_at", "updated_at")


@register_connector
class ServiceOSConnector(BaseConnector):
    """Read-only ServiceOS connector: open tickets per account, no
    customer user details stored.
    """

    tool = "serviceos"

    def __init__(
        self,
        api_key: Optional[str] = None,
        company_id: Optional[str] = None,
        org_id: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id
        self._org_id = org_id or _DEFAULT_ORG_ID

    def _headers(self) -> dict:
        # service-os's own auth is a bearer token; every request is also
        # org-scoped via the x-org-id header (tickets.routes.ts).
        return {
            "Authorization": f"Bearer {self._api_key}",
            "x-org-id": self._org_id,
            "Accept": "application/json",
        }

    async def test_connection(self) -> bool:
        """A key that can read one page of tickets counts as reachable.
        No key configured is always unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/api/tickets",
                    headers=self._headers(),
                    params={"limit": _PAGE_LIMIT, "offset": 0},
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def _minimize(self, ticket: dict) -> dict:
        """Strip a raw ServiceOS ticket down to the account-level,
        non-identifying fields this connector is allowed to store (same
        discipline as SD-65/SD-92).
        """
        row = {
            "record_type": "ticket",
            "external_id": str(ticket["ticket_id"]),
            "title": ticket.get("title"),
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
            raise ValueError("No ServiceOS API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                f"{_BASE_URL}/api/tickets",
                headers=self._headers(),
                params={"limit": _PAGE_LIMIT, "offset": 0},
            )
            resp.raise_for_status()
            tickets = resp.json().get("data", {}).get("items", [])

            for ticket in tickets:
                row = self._minimize(ticket)
                self._store(row["external_id"], row)
                yield row
