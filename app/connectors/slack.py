"""SD-57: As an owner, I want to connect Slack, so that moves reach
people there.

Per the gap analysis (docs/gap-analysis.md, SD-57 row): "Adapt.
core/src/backend/app/api/v1/endpoints/sync_connections.py:182 — GET
/api/v1/public/memory/v2/connections/authorize, confirmed real and
mounted exactly as the endpoints doc claims. Allow-list enforcement for
approved private channels is new work, not present in the platform
endpoint."

AC: "Slack connects through the existing platform connection." That
platform OAuth connect/callback flow (core's
/api/v1/public/memory/v2/connections/authorize) is the frontend-facing
piece and is out of this backend's scope to re-host — this repo already
has its own equivalent "existing platform connection" for every other
tool (SD-08's credential vault, wired through app/routers/connections.py
PUT /companies/{id}/connections/{tool}). Slack is connected the exact
same way every other connector in this contract is: a token saved via
that existing endpoint, scoped by company_id, decrypted and handed to
this connector by `_instantiate_connector` — nothing new needed in the
router for that half of the AC.

AC: "It reads only approved private channels." This is the new work the
gap analysis calls out — no enforcement point exists anywhere in the
platform today. app/stores/slack_channel_allowlist.py adds a
company-scoped approved-channel allow-list; this connector lists
reachable channels via Slack's own conversations.list, keeps only the
ones that are both (a) private (is_private is True — never a public
channel, regardless of what's in the allow-list) and (b) present in this
company's approved set, and only ever calls conversations.history for
that filtered subset. A channel never approved is never read, by
construction — fetch_rows() does not even issue the history call for it.

DoD: "Read-only connectors." Every Slack call this connector makes is a
GET against the Slack Web API (conversations.list,
conversations.history) — nothing here posts, edits or deletes a Slack
message, matching SD-13's HubSpotConnector and SD-15's StripeConnector.

DoD: "No AI arithmetic." This module does no scoring, classification or
summarization of message content — it only reads and yields Slack's raw
message rows, same as every other connector in this contract.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.slack_channel_allowlist import approved_channels_for_company

_BASE_URL = "https://slack.com/api"
_TIMEOUT_SECONDS = 10.0


@register_connector
class SlackConnector(BaseConnector):
    """Read-only Slack connector: messages from this company's approved
    private channels only."""

    tool = "slack"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}

    async def test_connection(self) -> bool:
        """A key that can list conversations, and that Slack itself
        reports `ok: true` for, counts as reachable. No key configured,
        or a key Slack rejects, is always unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/conversations.list",
                    headers=self._headers(),
                )
            if resp.status_code != 200:
                return False
            return bool(resp.json().get("ok"))
        except httpx.HTTPError:
            return False

    async def _list_private_channels(self, client: httpx.AsyncClient) -> list[dict]:
        """GET every reachable channel, returning only the private ones.
        A public channel is never returned here, regardless of what a
        company may have approved — the allow-list only narrows an
        already-private set, it never widens it to public channels.
        """
        resp = await client.get(f"{_BASE_URL}/conversations.list", headers=self._headers())
        resp.raise_for_status()
        channels = resp.json().get("channels", [])
        return [channel for channel in channels if channel.get("is_private")]

    async def _history(self, client: httpx.AsyncClient, channel_id: str) -> list[dict]:
        resp = await client.get(
            f"{_BASE_URL}/conversations.history",
            headers=self._headers(),
            params={"channel": channel_id},
        )
        resp.raise_for_status()
        return resp.json().get("messages", [])

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No Slack API key configured for this company")

        approved = approved_channels_for_company(self._company_id) if self._company_id else set()
        if not approved:
            return

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            private_channels = await self._list_private_channels(client)
            # Only a channel that is BOTH private AND explicitly approved
            # is ever read — the allow-list check and the privacy check
            # are independent, so neither one alone is enough to read a
            # channel.
            readable_channels = [
                channel for channel in private_channels if channel["id"] in approved
            ]

            for channel in readable_channels:
                for message in await self._history(client, channel["id"]):
                    row = {
                        "record_type": "message",
                        "channel_id": channel["id"],
                        "channel_name": channel.get("name"),
                        "external_id": message.get("ts"),
                        "text": message.get("text"),
                        "user": message.get("user"),
                    }
                    yield row
