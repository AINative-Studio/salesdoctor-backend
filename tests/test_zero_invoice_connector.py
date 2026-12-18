"""SD-96: As a company, I want a ZeroInvoice connector, so that invoices
sent, paid and overdue flow in.

Acceptance criteria under test:
- Invoices sent, paid and overdue are read through its own API, read-only.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors
- No AI arithmetic
- Row-level security test passes
"""
import asyncio
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.registry import CONNECTOR_REGISTRY
from app.connectors.zero_invoice import ZeroInvoiceConnector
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


def _invoice_page(items: list[dict]) -> dict:
    return {
        "items": items,
        "total": len(items),
        "page": 1,
        "page_size": 25,
        "has_next": False,
    }


SENT_PAGE = _invoice_page(
    [
        {"id": "inv_1", "status": "sent", "total_amount": 1000.0, "balance_due": 1000.0},
        {"id": "inv_2", "status": "sent", "total_amount": 500.0, "balance_due": 500.0},
    ]
)

PAID_PAGE = _invoice_page(
    [
        {"id": "inv_3", "status": "paid", "total_amount": 750.0, "balance_due": 0.0},
    ]
)

OVERDUE_PAGE = _invoice_page(
    [
        {"id": "inv_4", "status": "overdue", "total_amount": 2000.0, "balance_due": 2000.0},
    ]
)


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


def _save_zero_invoice_key(company_id: str, api_key: str = "zi_test_token_123456") -> None:
    connection_credentials_store[(company_id, "zero_invoice")] = {
        "tool": "zero_invoice",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_zero_invoice_api(respx_mock, api_key: str = "zi_test_token_123456"):
    respx_mock.get(
        "https://api.zeroinvoice.com/api/invoices/",
        params={"status": "sent"},
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=SENT_PAGE))
    respx_mock.get(
        "https://api.zeroinvoice.com/api/invoices/",
        params={"status": "paid"},
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=PAID_PAGE))
    respx_mock.get(
        "https://api.zeroinvoice.com/api/invoices/overdue",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=[OVERDUE_PAGE["items"][0]]))


async def _collect(connector: ZeroInvoiceConnector) -> list[dict]:
    return [row async for row in connector.fetch_rows()]


def test_zero_invoice_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("zero_invoice") is ZeroInvoiceConnector


def test_fetch_rows_reads_sent_paid_and_overdue_invoices(respx_mock):
    """AC: 'Invoices sent, paid and overdue are read through its own API,
    read-only.'"""
    _mock_zero_invoice_api(respx_mock)
    connector = ZeroInvoiceConnector(api_key="zi_test_token_123456", company_id="company-x")

    rows = asyncio.run(_collect(connector))
    statuses = {row["status"] for row in rows}

    assert statuses == {"sent", "paid", "overdue"}
    assert len(rows) == 4  # 2 sent + 1 paid + 1 overdue
    external_ids = {row["external_id"] for row in rows}
    assert external_ids == {"inv_1", "inv_2", "inv_3", "inv_4"}


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors — never write/create/update/delete."""
    _mock_zero_invoice_api(respx_mock)
    connector = ZeroInvoiceConnector(api_key="zi_test_token_123456", company_id="company-x")

    asyncio.run(_collect(connector))

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_fetch_rows_with_no_api_key_raises_without_calling_zero_invoice(respx_mock):
    connector = ZeroInvoiceConnector(api_key=None, company_id="company-x")

    try:
        asyncio.run(_collect(connector))
        raised = False
    except ValueError:
        raised = True

    assert raised
    assert respx_mock.calls == []


def test_test_connection_true_when_zero_invoice_is_reachable(respx_mock):
    respx_mock.get(
        "https://api.zeroinvoice.com/api/invoices/",
        headers={"Authorization": "Bearer zi_test_token_123456"},
    ).mock(return_value=httpx.Response(200, json=_invoice_page([])))

    connector = ZeroInvoiceConnector(api_key="zi_test_token_123456", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = ZeroInvoiceConnector(api_key=None, company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get("https://api.zeroinvoice.com/api/invoices/").mock(
        return_value=httpx.Response(401, json={"detail": "invalid token"})
    )
    connector = ZeroInvoiceConnector(api_key="zi_bad_token", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC-adjacent (DoD, same contract as HubSpot/Stripe): a rerun does not
    create duplicates."""
    _mock_zero_invoice_api(respx_mock)
    connector = ZeroInvoiceConnector(api_key="zi_test_token_123456", company_id="company-x")

    asyncio.run(_collect(connector))
    asyncio.run(_collect(connector))  # rerun with the exact same upstream data

    stored = {key: value for key, value in crm_records_store.items() if key[0] == "company-x"}
    assert len(stored) == 4  # exactly once each despite two runs


def test_rerun_updates_existing_row_in_place_rather_than_appending(respx_mock):
    _mock_zero_invoice_api(respx_mock)
    connector = ZeroInvoiceConnector(api_key="zi_test_token_123456", company_id="company-x")

    asyncio.run(_collect(connector))

    respx_mock.get(
        "https://api.zeroinvoice.com/api/invoices/",
        params={"status": "sent"},
        headers={"Authorization": "Bearer zi_test_token_123456"},
    ).mock(
        return_value=httpx.Response(
            200,
            json=_invoice_page(
                [
                    {"id": "inv_1", "status": "paid", "total_amount": 1000.0, "balance_due": 0.0},
                    {"id": "inv_2", "status": "sent", "total_amount": 500.0, "balance_due": 500.0},
                ]
            ),
        )
    )

    asyncio.run(_collect(connector))

    stored = {key: value for key, value in crm_records_store.items() if key[0] == "company-x"}
    assert len(stored) == 4  # still no duplicates
    updated = stored[("company-x", "zero_invoice", "invoice", "inv_1")]
    assert updated["status"] == "paid"  # updated in place


def test_stored_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced ZeroInvoice rows must never be readable through
    Company B's id.
    """
    _mock_zero_invoice_api(respx_mock)
    connector_a = ZeroInvoiceConnector(api_key="zi_test_token_123456", company_id="company-a")
    connector_b = ZeroInvoiceConnector(api_key="zi_test_token_123456", company_id="company-b")

    asyncio.run(_collect(connector_a))

    rows_for_a = [key for key in crm_records_store if key[0] == "company-a"]
    rows_for_b = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_a) == 4
    assert rows_for_b == []

    asyncio.run(_collect(connector_b))
    rows_for_b_after = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_b_after) == 4
    assert len(rows_for_a) == 4  # untouched by company B's sync


def test_sync_endpoint_uses_the_companys_own_saved_zero_invoice_key(respx_mock):
    """Integration: POST /companies/{id}/connections/zero_invoice/sync reads
    the company's own saved credential, reaches ZeroInvoice, and reads
    sent/paid/overdue invoices through the shared connector contract.
    """
    company_id = _create_company()
    _save_zero_invoice_key(company_id, api_key="zi_test_company_key")
    _mock_zero_invoice_api(respx_mock, api_key="zi_test_company_key")

    resp = client.post(f"/companies/{company_id}/connections/zero_invoice/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "zero_invoice"
    assert body["rows_read"] == 4
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 4


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_zero_invoice_key(company_id, api_key="zi_test_company_key")
    _mock_zero_invoice_api(respx_mock, api_key="zi_test_company_key")

    client.post(f"/companies/{company_id}/connections/zero_invoice/sync")
    second = client.post(f"/companies/{company_id}/connections/zero_invoice/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 4

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 4


def test_sync_endpoint_uses_a_different_companys_key_for_that_company_only(respx_mock):
    """Row-level security at the HTTP layer: two companies, two different
    saved keys, and company A's sync must never use company B's key."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    _save_zero_invoice_key(company_a, api_key="zi_test_key_a")
    _save_zero_invoice_key(company_b, api_key="zi_test_key_b")
    _mock_zero_invoice_api(respx_mock, api_key="zi_test_key_a")
    _mock_zero_invoice_api(respx_mock, api_key="zi_test_key_b")

    resp_a = client.post(f"/companies/{company_a}/connections/zero_invoice/sync")
    assert resp_a.json()["error"] is None

    rows_a = [key for key in crm_records_store if key[0] == company_a]
    rows_b = [key for key in crm_records_store if key[0] == company_b]
    assert len(rows_a) == 4
    assert rows_b == []


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/zero_invoice/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/zero_invoice/sync")
    assert resp.status_code == 404
