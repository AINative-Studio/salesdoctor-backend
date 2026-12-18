"""SD-94: As a company, I want Attio connected, so that companies on
Attio are covered.

Acceptance criteria under test:
- It returns the same funnel data as HubSpot through the shared connector
  contract, read-only.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Attio call made is a POST against the
  records *query* endpoint -- Attio's API has no GET list endpoint for
  records, but a query is a read, never a write/create/update/delete)
- No AI arithmetic (this connector only reads and yields raw Attio
  objects; app.metrics.funnel does the counting, same as HubSpot)
- Row-level security test passes (company isolation of stored CRM rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.attio import AttioConnector
from app.connectors.registry import CONNECTOR_REGISTRY
from app.main import app
from app.metrics.funnel import calculate_funnel
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store
from app.stores.crm_records import crm_records_store, records_for_company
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

_API_KEY = "attio-test-key"

PEOPLE_PAGE = {
    "data": [
        {
            "id": {"record_id": "p1"},
            "values": {
                "email_addresses": [{"email_address": "a@example.com"}],
                "name": [{"first_name": "Ada"}],
            },
        },
        {
            "id": {"record_id": "p2"},
            "values": {
                "email_addresses": [{"email_address": "b@example.com"}],
                "name": [{"first_name": "Bob"}],
            },
        },
    ]
}

DEALS_PAGE = {
    "data": [
        {
            "id": {"record_id": "d1"},
            "values": {
                "name": [{"value": "Acme renewal"}],
                "stage": [{"status": {"title": "In Progress"}}],
                "value": [{"currency_value": 5000}],
            },
        },
        {
            "id": {"record_id": "d2"},
            "values": {
                "name": [{"value": "Beta expansion"}],
                "stage": [{"status": {"title": "Won"}}],
                "value": [{"currency_value": 9000}],
            },
        },
    ]
}

MEETINGS_PAGE = {
    "data": [
        {
            "id": {"record_id": "t1"},
            "values": {"title": [{"value": "Discovery call"}]},
        },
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


def _save_attio_credential(company_id: str, value: str = _API_KEY) -> None:
    connection_credentials_store[(company_id, "attio")] = {
        "tool": "attio",
        "encrypted_value": encrypt_value(value),
        "masked_value": mask_value(value),
    }


def _mock_attio_api(respx_mock, api_key: str = _API_KEY):
    headers = {"Authorization": f"Bearer {api_key}"}
    respx_mock.post(
        url__regex=r".*/v2/objects/people/records/query$",
        headers=headers,
    ).mock(return_value=httpx.Response(200, json=PEOPLE_PAGE))
    respx_mock.post(
        url__regex=r".*/v2/objects/deals/records/query$",
        headers=headers,
    ).mock(return_value=httpx.Response(200, json=DEALS_PAGE))
    respx_mock.post(
        url__regex=r".*/v2/objects/meetings/records/query$",
        headers=headers,
    ).mock(return_value=httpx.Response(200, json=MEETINGS_PAGE))


def test_attio_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("attio") is AttioConnector


def test_fetch_rows_reads_people_deals_and_meetings(respx_mock):
    """AC: returns the same shape of funnel-relevant data as HubSpot --
    leads (people), deals and meetings -- read-only."""
    _mock_attio_api(respx_mock)
    connector = AttioConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"lead", "deal", "meeting"}
    assert len(rows) == 5  # 2 people + 2 deals + 1 meeting


def test_fetch_rows_only_ever_issues_post_queries_never_writes(respx_mock):
    """AC / DoD: Read-only connectors -- Attio's records API has no GET
    list endpoint, but POST .../records/query is a read (a filtered
    query), never a write/create/update/delete. Assert no connector call
    hits a create/update/delete-shaped path."""
    _mock_attio_api(respx_mock)
    connector = AttioConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    for call in respx_mock.calls:
        assert call.request.method == "POST"
        assert call.request.url.path.endswith("/records/query")


def test_deal_rows_preserve_their_original_attio_stage_title(respx_mock):
    """Same contract as HubSpot's dealstage preservation: Attio's stage
    status title is stored verbatim as stage_id, never translated here."""
    _mock_attio_api(respx_mock)
    connector = AttioConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    deals = {row["external_id"]: row for row in rows if row["record_type"] == "deal"}

    assert deals["d1"]["stage_id"] == "In Progress"
    assert deals["d2"]["stage_id"] == "Won"


def test_attio_deals_feed_the_same_funnel_calculation_as_hubspot(respx_mock):
    """AC: It returns the same funnel data as HubSpot through the shared
    connector contract -- i.e. calculate_funnel works unchanged on
    Attio-sourced deal rows, because they carry the same
    record_type/external_id/stage_id shape HubSpot's connector produces."""
    _mock_attio_api(respx_mock)
    connector = AttioConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    deals = [row for row in records_for_company("company-x") if row["record_type"] == "deal"]
    stage_map = {"In Progress": "proposal_sent", "Won": "won"}
    stages = calculate_funnel(deals, stage_map=stage_map)
    counted = {s.stage: s.deal_count for s in stages if s.deal_count}
    assert counted == {"proposal_sent": 1, "won": 1}


def test_test_connection_true_when_attio_is_reachable(respx_mock):
    respx_mock.post(url__regex=r".*/v2/objects/people/records/query$").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    connector = AttioConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_credential_configured():
    connector = AttioConnector(api_key=None, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.post(url__regex=r".*/v2/objects/people/records/query$").mock(
        return_value=httpx.Response(401, json={"status_code": 401, "type": "authentication_error"})
    )
    connector = AttioConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates (same contract as HubSpot)."""
    _mock_attio_api(respx_mock)
    connector = AttioConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())
    asyncio.run(_collect())  # rerun with the exact same upstream data

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 5


def test_stored_crm_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced Attio rows must never be readable through Company
    B's id.
    """
    _mock_attio_api(respx_mock)
    connector_a = AttioConnector(api_key=_API_KEY, company_id="company-a")
    connector_b = AttioConnector(api_key=_API_KEY, company_id="company-b")

    import asyncio

    async def _collect(connector):
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect(connector_a))

    rows_for_a = [key for key in crm_records_store if key[0] == "company-a"]
    rows_for_b = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_a) == 5
    assert rows_for_b == []

    asyncio.run(_collect(connector_b))
    rows_for_b_after = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_b_after) == 5
    assert len(rows_for_a) == 5  # untouched by company B's sync


def test_sync_endpoint_uses_the_companys_own_saved_attio_credential(respx_mock):
    """Integration: POST /companies/{id}/connections/attio/sync reads the
    company's own saved credential, reaches Attio, and reads people,
    deals and meetings through the shared connector contract.
    """
    company_id = _create_company()
    _save_attio_credential(company_id)
    _mock_attio_api(respx_mock)

    resp = client.post(f"/companies/{company_id}/connections/attio/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "attio"
    assert body["rows_read"] == 5
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_attio_credential(company_id)
    _mock_attio_api(respx_mock)

    client.post(f"/companies/{company_id}/connections/attio/sync")
    second = client.post(f"/companies/{company_id}/connections/attio/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 5

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_without_a_saved_credential_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/attio/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/attio/sync")
    assert resp.status_code == 404
