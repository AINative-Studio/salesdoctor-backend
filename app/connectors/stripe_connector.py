"""SD-15: As a company, I want a Stripe connector, so that subscriptions,
revenue and churn flow in.

SD-27 addendum: each synced subscription row now also carries the
billing fields GRR/NRR need to compute Monthly Recurring Revenue --
`amount` (the subscription's first price item's unit amount, in cents),
`currency`, `interval` ("month"/"year", from that price's
`recurring.interval`), `created` and `canceled_at` (both ISO-8601,
converted from Stripe's Unix-timestamp fields). All of this is read from
the same `/v1/subscriptions` GET call SD-15 already makes
(https://stripe.com/docs/api/subscriptions/object) -- no new endpoint,
no new scope, still read-only. A subscription with no billing item
present (unexpected, but not assumed impossible) stores `amount`/
`interval` as None rather than guessing a number or crashing the sync.

core's `stripe_revenue.py` (core/src/backend/app/api/v1/ledger/
stripe_revenue.py, per this story's "Code to reuse" note) confirms the
real shape to adapt: a per-org Stripe Restricted API key (`rk_...`),
read-only against Charges/Invoices/Balance, stored encrypted and never
re-shown. That service wraps the real `stripe` SDK (core's
stripe_client.py) and its own Postgres-backed connection store — neither
of which exists in this repo. core's /connect (saving the key) is already
covered as-is by this repo's SD-08 credential vault (PUT
/companies/{id}/connections/stripe); what's adapted here is the sync
side: reading subscriptions and charge revenue with that stored key,
through this repo's BaseConnector contract (SD-11), with no new
dependency on the `stripe` SDK -- plain `httpx` against Stripe's REST
API, matching this repo's existing external-call convention
(app/auth/ainative_auth.py) and SD-13's HubSpotConnector.

AC: "A sync reads subscriptions and revenue with a read-only key." Only
GET requests are ever made (list subscriptions/charges) -- nothing in
this module can write back to Stripe. A key that doesn't look like a
Stripe Restricted key (`rk_...`) is refused before any call is made.

AC: "It reuses the existing Stripe connection from the platform." The
restricted key is handed in by the router (`_instantiate_connector` in
app/routers/connections.py), which reads it from SD-08's per-company
credential vault (app/stores/connection_credentials.py) and decrypts it
-- this connector never touches the vault directly, same contract as
HubSpotConnector.

AC: "A rerun does not create duplicates." Same mechanism as SD-13's
HubSpotConnector: each row is upserted into app/stores/crm_records.py
keyed by Stripe's own object id, so a rerun with the same upstream id
overwrites that row in place instead of appending a second copy.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of amounts -- it only reads and yields Stripe's
raw subscription/charge objects, same as BaseConnector's own contract.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.stripe.com"
_TIMEOUT_SECONDS = 10.0

#: A Stripe Restricted key always starts with rk_ (test or live mode). A
#: Secret key (sk_...) can write -- never acceptable here.
_READ_ONLY_KEY_PREFIX = "rk_"


@register_connector
class StripeConnector(BaseConnector):
    """Read-only Stripe connector: subscriptions and charge revenue."""

    tool = "stripe"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _require_readonly_key(self) -> str:
        """Return the configured key, refusing to proceed with no key or
        a key that isn't a Restricted (read-only) one. Raises ValueError
        rather than ever issuing a Stripe call otherwise.
        """
        if not self._api_key:
            raise ValueError("No Stripe API key configured for this company")
        if not self._api_key.startswith(_READ_ONLY_KEY_PREFIX):
            raise ValueError(
                "Stripe connection must use a read-only Restricted key (rk_...); "
                "refusing to use a non-read-only key"
            )
        return self._api_key

    def _headers(self, api_key: str) -> dict:
        return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}

    async def test_connection(self) -> bool:
        """A key that can read one page of subscriptions counts as
        reachable. No key, or a non-read-only key, is always unreachable,
        never a crash.
        """
        try:
            api_key = self._require_readonly_key()
        except ValueError:
            return False

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/v1/subscriptions",
                    headers=self._headers(api_key),
                    params={"limit": 1},
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def write_access_signal(self) -> str:
        """SD-10: Stripe is the one connector with a real write-access
        signal today -- its key prefix. A Restricted key (`rk_...`) is
        read-only by construction once scoped to read-only resources; any
        other configured key (notably a Secret key, `sk_...`, which can
        write) is reported as having write access. No key configured is
        reported "unknown" -- there is nothing to classify.
        """
        if not self._api_key:
            return "unknown"
        return "read_only" if self._api_key.startswith(_READ_ONLY_KEY_PREFIX) else "write"

    async def _list_all(self, client: httpx.AsyncClient, api_key: str, path: str) -> list[dict]:
        """GET every page of a Stripe list endpoint. Read-only: GET only,
        never any write verb."""
        rows: list[dict] = []
        params: dict[str, str] = {"limit": "100"}
        while True:
            resp = await client.get(path, headers=self._headers(api_key), params=params)
            resp.raise_for_status()
            page = resp.json()
            rows.extend(page.get("data", []))
            if not page.get("has_more"):
                break
            params["starting_after"] = page["data"][-1]["id"]
        return rows

    def _store(self, record_type: str, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, record_type, external_id, data)

    @staticmethod
    def _unix_to_iso(raw: Optional[int]) -> Optional[str]:
        """Stripe timestamps are Unix seconds; stored as ISO-8601 UTC so
        every consumer (e.g. app/metrics/retention.py) parses one
        consistent string format. None stays None -- never guessed."""
        if raw is None:
            return None
        return datetime.fromtimestamp(raw, tz=timezone.utc).isoformat()

    @staticmethod
    def _billing_fields(subscription: dict) -> dict:
        """Read the subscription's first price item for its recurring
        amount/currency/interval (SD-27). A subscription with no items
        present reports amount/currency/interval as None rather than
        guessing -- per code-quality.md, a value that cannot be read is
        reported as missing, never fabricated.
        """
        items = (subscription.get("items") or {}).get("data") or []
        if not items:
            return {"amount": None, "currency": None, "interval": None}

        price = items[0].get("price") or {}
        recurring = price.get("recurring") or {}
        return {
            "amount": price.get("unit_amount"),
            "currency": price.get("currency"),
            "interval": recurring.get("interval"),
        }

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        api_key = self._require_readonly_key()

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            for subscription in await self._list_all(client, api_key, f"{_BASE_URL}/v1/subscriptions"):
                row = {
                    "record_type": "subscription",
                    "external_id": subscription["id"],
                    "status": subscription.get("status"),
                    "customer": subscription.get("customer"),
                    "created": self._unix_to_iso(subscription.get("created")),
                    "canceled_at": self._unix_to_iso(subscription.get("canceled_at")),
                    **self._billing_fields(subscription),
                }
                self._store("subscription", subscription["id"], row)
                yield row

            for charge in await self._list_all(client, api_key, f"{_BASE_URL}/v1/charges"):
                row = {
                    "record_type": "revenue",
                    "external_id": charge["id"],
                    "amount": charge.get("amount"),
                    "currency": charge.get("currency"),
                    "paid": charge.get("paid"),
                }
                self._store("revenue", charge["id"], row)
                yield row
