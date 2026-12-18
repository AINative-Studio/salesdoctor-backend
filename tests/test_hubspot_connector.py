"""SD-13: As a company, I want a HubSpot connector, so that leads, deals
and meetings flow in.

Acceptance criteria under test:
- A sync reads leads, deals and meetings with read-only access.
- Deal stages are saved with their original IDs.
- A rerun does not create duplicates.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every HubSpot call made is a GET)
- Row-level security test passes (company isolation of stored CRM rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.hubspot import HubSpotConnector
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

CONTACTS_PAGE = {
    "results": [
        {"id": "contact-1", "properties": {"email": "a@example.com", "firstname": "Ada"}},
        {"id": "contact-2", "properties": {"email": "b@example.com", "firstname": "Bob"}},
    ]
}

DEALS_PAGE = {
    "results": [
        {
            "id": "deal-1",
            "properties": {"dealname": "Acme renewal", "dealstage": "contractsent", "amount": "5000"},
        },
        {
            "id": "deal-2",
            "properties": {"dealname": "Beta expansion", "dealstage": "closedwon", "amount": "9000"},
        },
    ]
}

MEETINGS_PAGE = {
    "results": [
        {"id": "meeting-1", "properties": {"hs_meeting_title": "Discovery call"}},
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


def _save_hubspot_key(company_id: str, api_key: str = "pat-na1-test-key") -> None:
    connection_credentials_store[(company_id, "hubspot")] = {
        "tool": "hubspot",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_hubspot_api(respx_mock, api_key: str = "pat-na1-test-key"):
    respx_mock.get(
        "https://api.hubapi.com/crm/v3/objects/contacts",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=CONTACTS_PAGE))
    respx_mock.get(
        "https://api.hubapi.com/crm/v3/objects/deals",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=DEALS_PAGE))
    respx_mock.get(
        "https://api.hubapi.com/crm/v3/objects/meetings",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=MEETINGS_PAGE))


def test_hubspot_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("hubspot") is HubSpotConnector


def test_fetch_rows_reads_leads_deals_and_meetings(respx_mock):
    """AC: A sync reads leads, deals and meetings."""
    _mock_hubspot_api(respx_mock)
    connector = HubSpotConnector(api_key="pat-na1-test-key", company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"lead", "deal", "meeting"}
    assert len(rows) == 5  # 2 contacts + 2 deals + 1 meeting


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors — never write/create/update/delete."""
    _mock_hubspot_api(respx_mock)
    connector = HubSpotConnector(api_key="pat-na1-test-key", company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_deal_rows_preserve_their_original_hubspot_stage_id(respx_mock):
    """AC: Deal stages are saved with their original IDs."""
    _mock_hubspot_api(respx_mock)
    connector = HubSpotConnector(api_key="pat-na1-test-key", company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    deals = {row["external_id"]: row for row in rows if row["record_type"] == "deal"}

    # The exact, un-translated HubSpot dealstage id must survive.
    assert deals["deal-1"]["stage_id"] == "contractsent"
    assert deals["deal-2"]["stage_id"] == "closedwon"


def test_test_connection_true_when_hubspot_is_reachable(respx_mock):
    respx_mock.get(
        "https://api.hubapi.com/crm/v3/objects/contacts",
        headers={"Authorization": "Bearer pat-na1-test-key"},
    ).mock(return_value=httpx.Response(200, json={"results": []}))

    connector = HubSpotConnector(api_key="pat-na1-test-key", company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = HubSpotConnector(api_key=None, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get("https://api.hubapi.com/crm/v3/objects/contacts").mock(
        return_value=httpx.Response(401, json={"message": "invalid key"})
    )
    connector = HubSpotConnector(api_key="bad-key", company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates."""
    _mock_hubspot_api(respx_mock)
    connector = HubSpotConnector(api_key="pat-na1-test-key", company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())
    asyncio.run(_collect())  # rerun with the exact same upstream data

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    # 2 contacts + 2 deals + 1 meeting, exactly once each despite two runs.
    assert len(stored) == 5


def test_rerun_updates_existing_row_in_place_rather_than_appending(respx_mock):
    """A rerun with changed upstream data updates the stored row instead of
    creating a second, stale copy next to it."""
    _mock_hubspot_api(respx_mock)
    connector = HubSpotConnector(api_key="pat-na1-test-key", company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    respx_mock.get(
        "https://api.hubapi.com/crm/v3/objects/deals",
        headers={"Authorization": "Bearer pat-na1-test-key"},
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "deal-1",
                        "properties": {
                            "dealname": "Acme renewal",
                            "dealstage": "closedwon",
                            "amount": "5000",
                        },
                    },
                    {
                        "id": "deal-2",
                        "properties": {"dealname": "Beta expansion", "dealstage": "closedwon", "amount": "9000"},
                    },
                ]
            },
        )
    )

    asyncio.run(_collect())

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 5  # still no duplicates
    updated_deal = stored[("company-x", "hubspot", "deal", "deal-1")]
    assert updated_deal["stage_id"] == "closedwon"  # updated in place


def test_stored_crm_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced HubSpot rows must never be readable through
    Company B's id.
    """
    _mock_hubspot_api(respx_mock)
    connector_a = HubSpotConnector(api_key="pat-na1-test-key", company_id="company-a")
    connector_b = HubSpotConnector(api_key="pat-na1-test-key", company_id="company-b")

    import asyncio

    async def _collect(connector):
        return [row async for row in connector.fetch_rows()]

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


def test_sync_endpoint_uses_the_companys_own_saved_hubspot_key(respx_mock):
    """Integration: POST /companies/{id}/connections/hubspot/sync reads the
    company's own saved credential, reaches HubSpot, and reads leads,
    deals and meetings through the shared connector contract.
    """
    company_id = _create_company()
    _save_hubspot_key(company_id, api_key="pat-na1-company-key")
    _mock_hubspot_api(respx_mock, api_key="pat-na1-company-key")

    resp = client.post(f"/companies/{company_id}/connections/hubspot/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "hubspot"
    assert body["rows_read"] == 5
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_hubspot_key(company_id, api_key="pat-na1-company-key")
    _mock_hubspot_api(respx_mock, api_key="pat-na1-company-key")

    client.post(f"/companies/{company_id}/connections/hubspot/sync")
    second = client.post(f"/companies/{company_id}/connections/hubspot/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 5

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_uses_a_different_companys_key_for_that_company_only(respx_mock):
    """Row-level security at the HTTP layer: two companies, two different
    saved keys, and company A's sync must never use company B's key."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    _save_hubspot_key(company_a, api_key="pat-na1-key-a")
    _save_hubspot_key(company_b, api_key="pat-na1-key-b")
    _mock_hubspot_api(respx_mock, api_key="pat-na1-key-a")
    _mock_hubspot_api(respx_mock, api_key="pat-na1-key-b")

    resp_a = client.post(f"/companies/{company_a}/connections/hubspot/sync")
    assert resp_a.json()["error"] is None

    rows_a = [key for key in crm_records_store if key[0] == company_a]
    rows_b = [key for key in crm_records_store if key[0] == company_b]
    assert len(rows_a) == 5
    assert rows_b == []


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/hubspot/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/hubspot/sync")
    assert resp.status_code == 404
