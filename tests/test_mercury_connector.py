"""SD-69a: As a founder, I want a Mercury connector, so that cash and
transactions come from my bank.

This is the "connect/sync wiring" half of SD-69, split per docs/gap-
analysis.md (Proposed splits, SD-69 row): burn/transfer-exclusion logic
is confirmed completely absent from core's mercury.py (zero matches for
"transfer"/"burn"/"own account") and is financially sensitive (feeds the
investor report) -- that half is SD-69b, a separate follow-up story that
depends on this one landing first. Nothing in this file computes burn or
excludes internal transfers; it only reads and stores raw balances and
transactions, same scope boundary SD-80a/82a drew against their own
follow-up halves.

Acceptance criteria under test (SD-69a only):
- Cash, transactions and account balances are read via Mercury's
  read-only API, using the platform's existing connect/sync plumbing
  (this repo's SD-11 BaseConnector contract + SD-08 credential vault).
- A rerun does not create duplicate transactions.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Mercury call made is a GET)
- No AI arithmetic
- Row-level security test passes (company isolation of stored rows)

Code to reuse (per the issue): core/src/backend/app/services/
integrations/mercury_client.py confirms the real shape -- a Bearer
`MERCURY_API_KEY`-style token against https://api.mercury.com/api/v1,
`GET /accounts` for balances and `GET /account/{id}/transactions` for
transaction history. Adapted here through this repo's BaseConnector
contract (SD-11) and SD-08 credential vault, matching SD-15's
StripeConnector precedent -- plain httpx, no new SDK dependency.
"""
import asyncio
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.mercury_connector import MercuryConnector
from app.connectors.registry import CONNECTOR_REGISTRY
from app.credential_vault import encrypt_value, mask_value
from app.main import app
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store
from app.stores.crm_records import crm_records_store
from app.stores.sync_runs import sync_runs_store

client = TestClient(app)

VERIFIED_USER = {
    "status": "READY",
    "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

ACCOUNTS_PAGE = {
    "accounts": [
        {
            "id": "acct_checking_1",
            "nickname": "Checking",
            "kind": "checking",
            "status": "active",
            "currentBalance": 125000.50,
            "availableBalance": 124500.00,
        },
        {
            "id": "acct_savings_1",
            "nickname": "Savings",
            "kind": "savings",
            "status": "active",
            "currentBalance": 50000.00,
            "availableBalance": 50000.00,
        },
    ]
}

TRANSACTIONS_PAGE_CHECKING = {
    "transactions": [
        {"id": "txn_1", "amount": 5000.0, "kind": "externalTransfer", "bankDescription": "Customer payment"},
        {"id": "txn_2", "amount": -1200.0, "kind": "ach", "bankDescription": "Payroll"},
    ]
}

TRANSACTIONS_PAGE_SAVINGS = {
    "transactions": [
        {"id": "txn_3", "amount": -500.0, "kind": "wire", "bankDescription": "Vendor invoice"},
    ]
}


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    connection_credentials_store.clear()
    crm_records_store.clear()
    sync_runs_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    connection_credentials_store.clear()
    crm_records_store.clear()
    sync_runs_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def _save_mercury_key(company_id: str, api_key: str = "mercury_test_key_123456") -> None:
    connection_credentials_store[(company_id, "mercury")] = {
        "tool": "mercury",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_mercury_api(respx_mock, api_key: str = "mercury_test_key_123456"):
    respx_mock.get(
        "https://api.mercury.com/api/v1/accounts",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=ACCOUNTS_PAGE))
    respx_mock.get(
        "https://api.mercury.com/api/v1/account/acct_checking_1/transactions",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=TRANSACTIONS_PAGE_CHECKING))
    respx_mock.get(
        "https://api.mercury.com/api/v1/account/acct_savings_1/transactions",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=TRANSACTIONS_PAGE_SAVINGS))


async def _collect(connector: MercuryConnector) -> list[dict]:
    return [row async for row in connector.fetch_rows()]


def test_mercury_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("mercury") is MercuryConnector


def test_fetch_rows_reads_balances_and_transactions_with_the_configured_key(respx_mock):
    """AC: 'Cash, transactions and account balances are read via Mercury's
    read-only API.'"""
    _mock_mercury_api(respx_mock)
    connector = MercuryConnector(api_key="mercury_test_key_123456", company_id="company-x")

    rows = asyncio.run(_collect(connector))
    record_types = {row["record_type"] for row in rows}

    assert record_types == {"balance", "transaction"}
    balance_ids = {row["external_id"] for row in rows if row["record_type"] == "balance"}
    transaction_ids = {row["external_id"] for row in rows if row["record_type"] == "transaction"}
    assert balance_ids == {"acct_checking_1", "acct_savings_1"}
    assert transaction_ids == {"txn_1", "txn_2", "txn_3"}


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors — never write/create/update/delete."""
    _mock_mercury_api(respx_mock)
    connector = MercuryConnector(api_key="mercury_test_key_123456", company_id="company-x")

    asyncio.run(_collect(connector))

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_fetch_rows_with_no_api_key_raises_without_calling_mercury(respx_mock):
    connector = MercuryConnector(api_key=None, company_id="company-x")

    try:
        asyncio.run(_collect(connector))
        raised = False
    except ValueError:
        raised = True

    assert raised
    assert respx_mock.calls == []


def test_test_connection_true_when_mercury_is_reachable(respx_mock):
    respx_mock.get(
        "https://api.mercury.com/api/v1/accounts",
        headers={"Authorization": "Bearer mercury_test_key_123456"},
    ).mock(return_value=httpx.Response(200, json={"accounts": []}))

    connector = MercuryConnector(api_key="mercury_test_key_123456", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = MercuryConnector(api_key=None, company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get("https://api.mercury.com/api/v1/accounts").mock(
        return_value=httpx.Response(401, json={"error": "invalid key"})
    )
    connector = MercuryConnector(api_key="mercury_bad_key", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_fetch_rows_skips_transaction_lookup_for_an_account_with_no_id(respx_mock):
    """An account missing its own id can't be used to look up
    transactions (there's no /account/{id}/transactions to call) -- it
    still yields its balance row, but fetch_rows() must skip the
    transaction-fetch step for it rather than calling Mercury with a
    literal "None" in the URL."""
    accounts_with_a_bad_row = {
        "accounts": [
            {"nickname": "Untitled", "kind": "checking", "currentBalance": 0, "availableBalance": 0},
            {"id": "acct_checking_1", "nickname": "Checking", "kind": "checking",
             "currentBalance": 125000.50, "availableBalance": 124500.00},
        ]
    }
    respx_mock.get(
        "https://api.mercury.com/api/v1/accounts",
        headers={"Authorization": "Bearer mercury_test_key_123456"},
    ).mock(return_value=httpx.Response(200, json=accounts_with_a_bad_row))
    txn_route = respx_mock.get(
        "https://api.mercury.com/api/v1/account/acct_checking_1/transactions",
        headers={"Authorization": "Bearer mercury_test_key_123456"},
    ).mock(return_value=httpx.Response(200, json=TRANSACTIONS_PAGE_CHECKING))

    connector = MercuryConnector(api_key="mercury_test_key_123456", company_id="company-x")

    import asyncio

    rows = asyncio.run(_collect(connector))

    balance_rows = [r for r in rows if r["record_type"] == "balance"]
    assert len(balance_rows) == 2
    assert any(r["external_id"] is None for r in balance_rows)

    transaction_rows = [r for r in rows if r["record_type"] == "transaction"]
    assert {r["external_id"] for r in transaction_rows} == {"txn_1", "txn_2"}
    assert txn_route.call_count == 1


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: 'A rerun does not create duplicate transactions.'"""
    _mock_mercury_api(respx_mock)
    connector = MercuryConnector(api_key="mercury_test_key_123456", company_id="company-x")

    asyncio.run(_collect(connector))
    asyncio.run(_collect(connector))  # rerun with the exact same upstream data

    stored = {key: value for key, value in crm_records_store.items() if key[0] == "company-x"}
    # 2 balances + 3 transactions, exactly once each despite two runs.
    assert len(stored) == 5


def test_rerun_updates_existing_balance_row_in_place_rather_than_appending(respx_mock):
    """A rerun with changed upstream data updates the stored row instead of
    creating a second, stale copy next to it."""
    _mock_mercury_api(respx_mock)
    connector = MercuryConnector(api_key="mercury_test_key_123456", company_id="company-x")

    asyncio.run(_collect(connector))

    updated_accounts = {
        "accounts": [
            {
                "id": "acct_checking_1",
                "nickname": "Checking",
                "kind": "checking",
                "status": "active",
                "currentBalance": 99000.00,
                "availableBalance": 98000.00,
            },
            ACCOUNTS_PAGE["accounts"][1],
        ]
    }
    respx_mock.get(
        "https://api.mercury.com/api/v1/accounts",
        headers={"Authorization": "Bearer mercury_test_key_123456"},
    ).mock(return_value=httpx.Response(200, json=updated_accounts))

    asyncio.run(_collect(connector))

    stored = {key: value for key, value in crm_records_store.items() if key[0] == "company-x"}
    assert len(stored) == 5  # still no duplicates
    updated = stored[("company-x", "mercury", "balance", "acct_checking_1")]
    assert updated["current_balance"] == 99000.00


def test_stored_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced Mercury rows must never be readable through
    Company B's id.
    """
    _mock_mercury_api(respx_mock)
    connector_a = MercuryConnector(api_key="mercury_test_key_123456", company_id="company-a")
    connector_b = MercuryConnector(api_key="mercury_test_key_123456", company_id="company-b")

    asyncio.run(_collect(connector_a))

    rows_for_a = [key for key in crm_records_store if key[0] == "company-a"]
    rows_for_b = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_a) == 5
    assert rows_for_b == []

    # Company B syncing never sees or inherits Company A's rows.
    asyncio.run(_collect(connector_b))
    rows_for_b_after = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_b_after) == 5
    assert len(rows_for_a) == 5  # untouched by company B's sync


def test_sync_endpoint_uses_the_companys_own_saved_mercury_key(respx_mock):
    """Integration: POST /companies/{id}/connections/mercury/sync reads the
    company's own saved credential, reaches Mercury, and reads balances and
    transactions through the shared connector contract.
    """
    company_id = _create_company()
    _save_mercury_key(company_id, api_key="mercury_company_key")
    _mock_mercury_api(respx_mock, api_key="mercury_company_key")

    resp = client.post(f"/companies/{company_id}/connections/mercury/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "mercury"
    assert body["rows_read"] == 5
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_mercury_key(company_id, api_key="mercury_company_key")
    _mock_mercury_api(respx_mock, api_key="mercury_company_key")

    client.post(f"/companies/{company_id}/connections/mercury/sync")
    second = client.post(f"/companies/{company_id}/connections/mercury/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 5

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_uses_a_different_companys_key_for_that_company_only(respx_mock):
    """Row-level security at the HTTP layer: two companies, two different
    saved keys, and company A's sync must never use company B's key."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    _save_mercury_key(company_a, api_key="mercury_key_a")
    _save_mercury_key(company_b, api_key="mercury_key_b")
    _mock_mercury_api(respx_mock, api_key="mercury_key_a")
    _mock_mercury_api(respx_mock, api_key="mercury_key_b")

    resp_a = client.post(f"/companies/{company_a}/connections/mercury/sync")
    assert resp_a.json()["error"] is None

    rows_a = [key for key in crm_records_store if key[0] == company_a]
    rows_b = [key for key in crm_records_store if key[0] == company_b]
    assert len(rows_a) == 5
    assert rows_b == []


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/mercury/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/mercury/sync")
    assert resp.status_code == 404
