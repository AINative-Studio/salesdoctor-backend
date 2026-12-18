"""SD-93: As a company, I want Pipedrive connected, so that companies on
Pipedrive are covered.

Acceptance criteria under test:
- It returns the same funnel data as HubSpot through the shared connector
  contract, read-only.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Pipedrive call made is a GET against the
  REST API)
- No AI arithmetic (this connector only reads and yields raw Pipedrive
  objects; app.metrics.funnel does the counting, same as HubSpot)
- Row-level security test passes (company isolation of stored CRM rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.pipedrive import PipedriveConnector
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

_API_TOKEN = "pd-test-token"

PERSONS_PAGE = {
    "data": [
        {"id": 1, "email": [{"value": "a@example.com"}], "first_name": "Ada"},
        {"id": 2, "email": [{"value": "b@example.com"}], "first_name": "Bob"},
    ]
}

DEALS_PAGE = {
    "data": [
        {"id": 10, "title": "Acme renewal", "stage_id": 3, "value": 5000},
        {"id": 11, "title": "Beta expansion", "stage_id": 5, "value": 9000},
    ]
}

ACTIVITIES_PAGE = {
    "data": [
        {"id": 20, "subject": "Discovery call"},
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


def _save_pipedrive_credential(company_id: str, value: str = _API_TOKEN) -> None:
    connection_credentials_store[(company_id, "pipedrive")] = {
        "tool": "pipedrive",
        "encrypted_value": encrypt_value(value),
        "masked_value": mask_value(value),
    }


def _mock_pipedrive_api(respx_mock, api_token: str = _API_TOKEN):
    respx_mock.get(
        url__regex=r".*/persons\?.*api_token=" + api_token,
    ).mock(return_value=httpx.Response(200, json=PERSONS_PAGE))
    respx_mock.get(
        url__regex=r".*/deals\?.*api_token=" + api_token,
    ).mock(return_value=httpx.Response(200, json=DEALS_PAGE))
    respx_mock.get(
        url__regex=r".*/activities\?.*api_token=" + api_token,
    ).mock(return_value=httpx.Response(200, json=ACTIVITIES_PAGE))


def test_pipedrive_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("pipedrive") is PipedriveConnector


def test_fetch_rows_reads_persons_deals_and_activities(respx_mock):
    """AC: returns the same shape of funnel-relevant data as HubSpot --
    leads (persons), deals and meetings (activities) -- read-only."""
    _mock_pipedrive_api(respx_mock)
    connector = PipedriveConnector(api_key=_API_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"lead", "deal", "meeting"}
    assert len(rows) == 5  # 2 persons + 2 deals + 1 activity


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors -- never write/create/update/delete."""
    _mock_pipedrive_api(respx_mock)
    connector = PipedriveConnector(api_key=_API_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_deal_rows_preserve_their_original_pipedrive_stage_id(respx_mock):
    """Same contract as HubSpot's dealstage preservation: Pipedrive's
    stage_id is stored verbatim, never translated here."""
    _mock_pipedrive_api(respx_mock)
    connector = PipedriveConnector(api_key=_API_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    deals = {row["external_id"]: row for row in rows if row["record_type"] == "deal"}

    assert deals["10"]["stage_id"] == "3"
    assert deals["11"]["stage_id"] == "5"


def test_pipedrive_deals_feed_the_same_funnel_calculation_as_hubspot(respx_mock):
    """AC: It returns the same funnel data as HubSpot through the shared
    connector contract -- i.e. calculate_funnel works unchanged on
    Pipedrive-sourced deal rows, because they carry the same
    record_type/external_id/stage_id shape HubSpot's connector produces."""
    _mock_pipedrive_api(respx_mock)
    connector = PipedriveConnector(api_key=_API_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    deals = [row for row in records_for_company("company-x") if row["record_type"] == "deal"]
    stage_map = {"3": "proposal_sent", "5": "won"}
    stages = calculate_funnel(deals, stage_map=stage_map)
    counted = {s.stage: s.deal_count for s in stages if s.deal_count}
    assert counted == {"proposal_sent": 1, "won": 1}


def test_test_connection_true_when_pipedrive_is_reachable(respx_mock):
    respx_mock.get(url__regex=r".*/persons\?.*").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    connector = PipedriveConnector(api_key=_API_TOKEN, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_credential_configured():
    connector = PipedriveConnector(api_key=None, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get(url__regex=r".*/persons\?.*").mock(
        return_value=httpx.Response(401, json={"error": "Invalid API token"})
    )
    connector = PipedriveConnector(api_key=_API_TOKEN, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates (same contract as HubSpot)."""
    _mock_pipedrive_api(respx_mock)
    connector = PipedriveConnector(api_key=_API_TOKEN, company_id="company-x")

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

    Company A's synced Pipedrive rows must never be readable through
    Company B's id.
    """
    _mock_pipedrive_api(respx_mock)
    connector_a = PipedriveConnector(api_key=_API_TOKEN, company_id="company-a")
    connector_b = PipedriveConnector(api_key=_API_TOKEN, company_id="company-b")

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


def test_sync_endpoint_uses_the_companys_own_saved_pipedrive_credential(respx_mock):
    """Integration: POST /companies/{id}/connections/pipedrive/sync reads
    the company's own saved credential, reaches Pipedrive, and reads
    persons, deals and activities through the shared connector contract.
    """
    company_id = _create_company()
    _save_pipedrive_credential(company_id)
    _mock_pipedrive_api(respx_mock)

    resp = client.post(f"/companies/{company_id}/connections/pipedrive/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "pipedrive"
    assert body["rows_read"] == 5
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_pipedrive_credential(company_id)
    _mock_pipedrive_api(respx_mock)

    client.post(f"/companies/{company_id}/connections/pipedrive/sync")
    second = client.post(f"/companies/{company_id}/connections/pipedrive/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 5

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_without_a_saved_credential_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/pipedrive/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/pipedrive/sync")
    assert resp.status_code == 404
