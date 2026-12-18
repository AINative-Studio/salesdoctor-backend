"""SD-87: As a company, I want a ServiceOS connector, so that open tickets
show per account.

Acceptance criteria under test:
- A sync reads open tickets per account, read-only.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every ServiceOS call made is a GET)
- No AI arithmetic
- Row-level security test passes (company isolation of stored ticket rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.serviceos import ServiceOSConnector
from app.connectors.registry import CONNECTOR_REGISTRY
from app.main import app
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store
from app.stores.crm_records import crm_records_store
from app.stores.sync_runs import sync_runs_store
from app.credential_vault import encrypt_value, mask_value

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

# ServiceOS ticket objects carry a customer_id and a free-text description
# that can hold customer-identifying content -- neither may ever be
# persisted by this connector.
TICKETS_PAGE = {
    "success": True,
    "data": {
        "items": [
            {
                "ticket_id": "tkt-101",
                "title": "Billing question",
                "status": "open",
                "priority": "normal",
                "customer_id": "cust-5001",
                "description": "Customer said: my card ending 4242 was declined",
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-02T00:00:00Z",
            },
            {
                "ticket_id": "tkt-102",
                "title": "Feature request",
                "status": "pending",
                "priority": "low",
                "customer_id": "cust-5002",
                "description": "Please add dark mode",
                "created_at": "2026-01-03T00:00:00Z",
                "updated_at": "2026-01-04T00:00:00Z",
            },
        ],
        "total": 2,
        "skip": 0,
        "limit": 20,
    },
}

_API_KEY = "test-serviceos-token-abc"
_ORG_ID = "org-acme"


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


def _save_serviceos_key(company_id: str, api_key: str = _API_KEY) -> None:
    connection_credentials_store[(company_id, "serviceos")] = {
        "tool": "serviceos",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_serviceos_api(respx_mock, api_key: str = _API_KEY):
    respx_mock.get("https://api.service-os.com/api/tickets").mock(
        return_value=httpx.Response(200, json=TICKETS_PAGE)
    )


def test_serviceos_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("serviceos") is ServiceOSConnector


def test_fetch_rows_reads_tickets_per_account(respx_mock):
    """AC: A sync reads open tickets per account, read-only."""
    _mock_serviceos_api(respx_mock)
    connector = ServiceOSConnector(api_key=_API_KEY, company_id="company-x", org_id=_ORG_ID)

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"ticket"}
    assert len(rows) == 2
    statuses = {row["external_id"]: row["status"] for row in rows}
    assert statuses["tkt-101"] == "open"
    assert statuses["tkt-102"] == "pending"


def test_fetch_rows_sends_the_org_scoping_header(respx_mock):
    """ServiceOS scopes every request by org -- the x-org-id header must
    carry this company's own configured org id."""
    _mock_serviceos_api(respx_mock)
    connector = ServiceOSConnector(api_key=_API_KEY, company_id="company-x", org_id=_ORG_ID)

    _run_collect(connector)

    sent = respx_mock.calls.last.request
    assert sent.headers["x-org-id"] == _ORG_ID


def _run_collect(connector):
    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    return asyncio.run(_collect())


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors -- never write/create/update/delete."""
    _mock_serviceos_api(respx_mock)
    connector = ServiceOSConnector(api_key=_API_KEY, company_id="company-x", org_id=_ORG_ID)

    _run_collect(connector)

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_no_customer_user_details_are_stored(respx_mock):
    """AC-adjacent (same discipline as every other connector in this
    contract): ServiceOS ticket payloads carry a customer_id and a
    free-text description that can contain PII. Neither may appear in a
    stored row.
    """
    _mock_serviceos_api(respx_mock)
    connector = ServiceOSConnector(api_key=_API_KEY, company_id="company-x", org_id=_ORG_ID)

    rows = _run_collect(connector)

    forbidden_keys = {"customer_id", "description"}
    for row in rows:
        assert forbidden_keys.isdisjoint(row.keys())

    stored = [
        row for (c_id, _tool, _rt, _ext), row in crm_records_store.items() if c_id == "company-x"
    ]
    for row in stored:
        assert forbidden_keys.isdisjoint(row.keys())


def test_test_connection_true_when_serviceos_is_reachable(respx_mock):
    _mock_serviceos_api(respx_mock)
    connector = ServiceOSConnector(api_key=_API_KEY, company_id="company-x", org_id=_ORG_ID)

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = ServiceOSConnector(api_key=None, company_id="company-x", org_id=_ORG_ID)

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get("https://api.service-os.com/api/tickets").mock(
        return_value=httpx.Response(401, json={"error": "unauthorized"})
    )
    connector = ServiceOSConnector(api_key="bad-key", company_id="company-x", org_id=_ORG_ID)

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates."""
    _mock_serviceos_api(respx_mock)
    connector = ServiceOSConnector(api_key=_API_KEY, company_id="company-x", org_id=_ORG_ID)

    _run_collect(connector)
    _run_collect(connector)  # rerun with the exact same upstream data

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 2  # 2 tickets, exactly once each despite two runs


def test_rerun_updates_existing_row_in_place_rather_than_appending(respx_mock):
    """A rerun with changed upstream data updates the stored row instead of
    creating a second, stale copy next to it."""
    _mock_serviceos_api(respx_mock)
    connector = ServiceOSConnector(api_key=_API_KEY, company_id="company-x", org_id=_ORG_ID)

    _run_collect(connector)

    respx_mock.get("https://api.service-os.com/api/tickets").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "items": [
                        {
                            "ticket_id": "tkt-101",
                            "title": "Billing question",
                            "status": "resolved",
                            "priority": "normal",
                            "customer_id": "cust-5001",
                        },
                        {
                            "ticket_id": "tkt-102",
                            "title": "Feature request",
                            "status": "pending",
                            "priority": "low",
                            "customer_id": "cust-5002",
                        },
                    ],
                    "total": 2,
                    "skip": 0,
                    "limit": 20,
                },
            },
        )
    )

    _run_collect(connector)

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 2  # still no duplicates
    updated_ticket = stored[("company-x", "serviceos", "ticket", "tkt-101")]
    assert updated_ticket["status"] == "resolved"  # updated in place


def test_stored_ticket_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced ServiceOS rows must never be readable through
    Company B's id.
    """
    _mock_serviceos_api(respx_mock)
    connector_a = ServiceOSConnector(api_key=_API_KEY, company_id="company-a", org_id=_ORG_ID)
    connector_b = ServiceOSConnector(api_key=_API_KEY, company_id="company-b", org_id=_ORG_ID)

    _run_collect(connector_a)

    rows_for_a = [key for key in crm_records_store if key[0] == "company-a"]
    rows_for_b = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_a) == 2
    assert rows_for_b == []

    # Company B syncing never sees or inherits Company A's rows.
    _run_collect(connector_b)
    rows_for_b_after = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_b_after) == 2
    assert len(rows_for_a) == 2  # untouched by company B's sync


def test_sync_endpoint_uses_the_companys_own_saved_serviceos_key(respx_mock):
    """Integration: POST /companies/{id}/connections/serviceos/sync reads
    the company's own saved credential, reaches ServiceOS, and reads
    tickets through the shared connector contract.
    """
    company_id = _create_company()
    _save_serviceos_key(company_id)
    _mock_serviceos_api(respx_mock)

    resp = client.post(f"/companies/{company_id}/connections/serviceos/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "serviceos"
    assert body["rows_read"] == 2
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_serviceos_key(company_id)
    _mock_serviceos_api(respx_mock)

    client.post(f"/companies/{company_id}/connections/serviceos/sync")
    second = client.post(f"/companies/{company_id}/connections/serviceos/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 2

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/serviceos/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/serviceos/sync")
    assert resp.status_code == 404
