"""SD-92: As a company, I want Intercom connected, so that open tickets
show per account.

Per the gap analysis (docs/gap-analysis.md, SD-92 row): "Build new. None
found. Intercom connector, same shape as SD-65." This module implements
the SD-11 BaseConnector contract for Intercom's own read-only
Conversations API (`GET /conversations`), following the exact shape of
SD-65's ZendeskConnector: a per-company credential handed in by the
router (app/routers/connections.py) from SD-08's credential vault, plain
`httpx` against the real REST API, rows upserted into
app/stores/crm_records.py keyed by Intercom's own conversation id.

Intercom's own support/ticketing surface is built on "conversations" --
there is no separate "tickets.json" endpoint the way Zendesk has one, so
this connector reads `GET /conversations` (Intercom's own Conversations
API, OAuth/Personal Access Token as a Bearer token) and treats each
conversation as one row of the same `record_type="ticket"` shape SD-65
already established, so a future multi-signal consumer (SD-31b) can read
either tool's rows identically.

Read-only by design (AC + DoD "Read-only connectors"): the only call this
connector makes is a GET against /conversations. Nothing here creates,
updates or deletes a conversation.

AC: "No customer user details are stored." An Intercom conversation
payload carries a `source.author` (the customer who opened it, with id,
email and name) and a `contacts` list of contact ids -- all customer user
details that AC forbids storing. This connector reads the full
conversation object off the wire but only ever extracts and stores a
fixed allow-list of account-level fields (id, title, state/priority,
created/updated timestamps) -- every user-identifying field is dropped
before a row is yielded or stored, not merely before it is displayed, so
the constraint holds at the sync/storage layer per the issue's own note.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of conversation data -- it only reads and yields a
minimized Intercom conversation shape, same as the other connectors in
this contract.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_TIMEOUT_SECONDS = 10.0
_BASE_URL = "https://api.intercom.io"

#: Allow-list of conversation fields that carry no customer user identity.
#: Anything not in this list (source, contacts, author, email, name, ...)
#: is never read into a stored/yielded row.
_SAFE_CONVERSATION_FIELDS = ("priority", "created_at", "updated_at")

#: Intercom's own conversation "state" maps to this contract's "status"
#: field, matching SD-65's ZendeskConnector row shape so a future
#: multi-signal consumer (SD-31b) can read either tool's rows identically.
_STATE_TO_STATUS_KEY = "state"


@register_connector
class IntercomConnector(BaseConnector):
    """Read-only Intercom connector: open tickets per account, no
    customer user details stored.
    """

    tool = "intercom"

    def __init__(
        self,
        api_key: Optional[str] = None,
        company_id: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _headers(self) -> dict:
        # Intercom auth: a Personal Access Token (or OAuth access token)
        # as a plain Bearer token -- unlike Zendesk, no username/password
        # encoding is needed.
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }

    async def test_connection(self) -> bool:
        """A token that can read one page of conversations counts as
        reachable. No key configured is always unreachable, never a
        crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/conversations",
                    headers=self._headers(),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def _minimize(self, conversation: dict) -> dict:
        """Strip a raw Intercom conversation down to the account-level,
        non-identifying fields this connector is allowed to store (AC:
        "No customer user details are stored").
        """
        row = {
            "record_type": "ticket",
            "external_id": str(conversation["id"]),
            "subject": conversation.get("title"),
            "status": conversation.get(_STATE_TO_STATUS_KEY),
        }
        for field in _SAFE_CONVERSATION_FIELDS:
            if field in conversation:
                row[field] = conversation[field]
        return row

    def _store(self, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, "ticket", external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No Intercom API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                f"{_BASE_URL}/conversations",
                headers=self._headers(),
            )
            resp.raise_for_status()
            conversations = resp.json().get("conversations", [])

            for conversation in conversations:
                row = self._minimize(conversation)
                self._store(row["external_id"], row)
                yield row
