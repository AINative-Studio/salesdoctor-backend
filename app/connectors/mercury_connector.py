"""SD-69a: As a founder, I want a Mercury connector, so that cash and
transactions come from my bank.

Split from the original SD-69 ("A Mercury connector", 3pts) per docs/
gap-analysis.md (Proposed splits, SD-69 row): burn/transfer-exclusion
logic is confirmed completely absent from core's mercury.py (zero
matches for "transfer"/"burn"/"own account") and is financially
sensitive, since it feeds the investor report. This module is the
foundational half only -- SD-69a, connect/sync wiring for cash,
transactions and balances. SD-69b (transfer-exclusion logic for burn,
depends on this story) is an explicit follow-up, not built here: this
connector does no burn calculation and does not classify or exclude any
transaction as an internal transfer. A transaction's raw `kind` field
(e.g. "internalTransfer") is stored as read from Mercury and nothing
else is done with it.

core's MercuryClient (core/src/backend/app/services/integrations/
mercury_client.py, per this story's "Code to reuse" note) confirms the
real shape to adapt: a Bearer `MERCURY_API_KEY`-style token against
https://api.mercury.com/api/v1, `GET /accounts` for balances and
`GET /account/{id}/transactions` for transaction history -- both
read-only. Adapted here through this repo's BaseConnector contract
(SD-11) and SD-08 credential vault, matching SD-15's StripeConnector
precedent: plain `httpx` against Mercury's REST API, no new SDK
dependency, same as this repo's existing external-call convention
(app/auth/ainative_auth.py).

AC: "Cash, transactions and account balances are read via Mercury's
read-only API, using the platform's existing connect/sync plumbing."
Only GET requests are ever made (list accounts / list transactions) --
nothing in this module can write back to Mercury.

AC: "It reuses the existing Mercury connection from the platform." The
API key is handed in by the router (`_instantiate_connector` in
app/routers/connections.py), which reads it from SD-08's per-company
credential vault (app/stores/connection_credentials.py) and decrypts it
-- this connector never touches the vault directly, same contract as
StripeConnector/HubSpotConnector.

AC: "A rerun does not create duplicate transactions." Same mechanism as
SD-15's StripeConnector: each row is upserted into
app/stores/crm_records.py keyed by Mercury's own object id, so a rerun
with the same upstream id overwrites that row in place instead of
appending a second copy.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of amounts -- it only reads and yields Mercury's
raw balance/transaction objects, same as BaseConnector's own contract.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.mercury.com/api/v1"
_TIMEOUT_SECONDS = 20.0


@register_connector
class MercuryConnector(BaseConnector):
    """Read-only Mercury connector: account balances and transactions.

    Burn/transfer-exclusion logic is explicitly out of scope here (SD-69b,
    a follow-up story) -- this connector only reads and stores Mercury's
    raw rows.
    """

    tool = "mercury"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _require_key(self) -> str:
        """Return the configured key, refusing to proceed with no key
        configured. Raises ValueError rather than ever issuing a Mercury
        call otherwise.
        """
        if not self._api_key:
            raise ValueError("No Mercury API key configured for this company")
        return self._api_key

    def _headers(self, api_key: str) -> dict:
        return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}

    async def test_connection(self) -> bool:
        """A key that can read the accounts list counts as reachable. No
        key configured is always unreachable, never a crash.
        """
        try:
            api_key = self._require_key()
        except ValueError:
            return False

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f"{_BASE_URL}/accounts",
                    headers=self._headers(api_key),
                )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def _list_accounts(self, client: httpx.AsyncClient, api_key: str) -> list[dict]:
        """GET every account on this Mercury org. Read-only: GET only."""
        resp = await client.get(f"{_BASE_URL}/accounts", headers=self._headers(api_key))
        resp.raise_for_status()
        return resp.json().get("accounts", []) or []

    async def _list_transactions(
        self, client: httpx.AsyncClient, api_key: str, account_id: str
    ) -> list[dict]:
        """GET every transaction for one account. Read-only: GET only."""
        resp = await client.get(
            f"{_BASE_URL}/account/{account_id}/transactions",
            headers=self._headers(api_key),
        )
        resp.raise_for_status()
        return resp.json().get("transactions", []) or []

    def _store(self, record_type: str, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, record_type, external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        api_key = self._require_key()

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            accounts = await self._list_accounts(client, api_key)

            for account in accounts:
                account_id = account.get("id")
                row = {
                    "record_type": "balance",
                    "external_id": account_id,
                    "account_name": account.get("nickname") or account.get("name"),
                    "account_kind": account.get("kind"),
                    "current_balance": account.get("currentBalance"),
                    "available_balance": account.get("availableBalance"),
                }
                self._store("balance", account_id, row)
                yield row

            for account in accounts:
                account_id = account.get("id")
                if not account_id:
                    continue
                for txn in await self._list_transactions(client, api_key, account_id):
                    txn_row = {
                        "record_type": "transaction",
                        "external_id": txn["id"],
                        "account_id": account_id,
                        "amount": txn.get("amount"),
                        # Mercury's raw transaction kind (e.g. "ach",
                        # "wire", "internalTransfer") is stored as-is.
                        # Classifying/excluding internal transfers from
                        # burn is SD-69b's job, not this connector's.
                        "kind": txn.get("kind"),
                        "description": txn.get("bankDescription"),
                    }
                    self._store("transaction", txn["id"], txn_row)
                    yield txn_row
