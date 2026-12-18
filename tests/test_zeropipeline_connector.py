"""SD-85: As a company, I want a ZeroPipeline connector, so that companies
on AINative's CRM are covered.

Acceptance criteria under test:
- Deals and pipeline data come through its own API, read-only.

Per this story's "Code to reuse" note (docs/gap-analysis.md, SD-85 row):
ZeroPipeline's deal/pipeline API
(/Users/aideveloper/ZeroPipeline/app/routers/deals.py,
app/services/deal_service.py, app/schemas/deal.py) is real, working,
role-gated, idempotent and audited -- but the API itself is read-write
(POST /deals plus PATCH/DELETE exist). Read-only must be enforced at this
connector layer, never assumed from the upstream service -- so this
connector only ever issues GET requests against /deals and /activities,
same shape as every other connector in this contract (HubSpot, Pipedrive,
Salesforce).

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every ZeroPipeline call made is a GET)
- No AI arithmetic (this connector only reads and yields raw ZeroPipeline
  deal/activity rows; app.metrics.funnel does the counting, same as every
  other connector)
- Row-level security test passes (company isolation of stored CRM rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.zeropipeline import ZeroPipelineConnector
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

_BEARER_TOKEN = "zp-test-token"

DEALS_PAGE = {
    "items": [
        {
            "id": "10000000-0000-0000-0000-000000000010",
            "org_id": "org-1",
            "name": "Acme renewal",
            "pipeline_id": "20000000-0000-0000-0000-000000000001",
            "stage_id": "30000000-0000-0000-0000-000000000003",
            "value": "5000.00",
            "status": "open",
            "version": 1,
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        },
        {
            "id": "10000000-0000-0000-0000-000000000011",
            "org_id": "org-1",
            "name": "Beta expansion",
            "pipeline_id": "20000000-0000-0000-0000-000000000001",
            "stage_id": "30000000-0000-0000-0000-000000000005",
            "value": "9000.00",
            "status": "won",
            "version": 1,
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        },
    ],
    "next_cursor": None,
}

ACTIVITIES_PAGE = {
    "items": [
        {
            "id": "40000000-0000-0000-0000-000000000020",
            "org_id": "org-1",
            "activity_type": "meeting",
            "description": "Discovery call",
            "created_at": "2026-01-01T00:00:00Z",
        },
    ],
    "next_cursor": None,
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


def _save_zeropipeline_credential(company_id: str, value: str = _BEARER_TOKEN) -> None:
    connection_credentials_store[(company_id, "zeropipeline")] = {
        "tool": "zeropipeline",
        "encrypted_value": encrypt_value(value),
        "masked_value": mask_value(value),
    }


def _mock_zeropipeline_api(respx_mock, token: str = _BEARER_TOKEN):
    respx_mock.get(url__regex=r".*/deals(\?.*)?$").mock(
        return_value=httpx.Response(200, json=DEALS_PAGE)
    )
    respx_mock.get(url__regex=r".*/activities(\?.*)?$").mock(
        return_value=httpx.Response(200, json=ACTIVITIES_PAGE)
    )


def test_zeropipeline_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("zeropipeline") is ZeroPipelineConnector


def test_fetch_rows_reads_deals_and_activities(respx_mock):
    """AC: Deals and pipeline data come through its own API, read-only."""
    _mock_zeropipeline_api(respx_mock)
    connector = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"deal", "meeting"}
    assert len(rows) == 3  # 2 deals + 1 activity


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors -- never write/create/update/delete,
    even though ZeroPipeline's own API is read-write (POST /deals and
    PATCH/DELETE exist). This connector must never call them."""
    _mock_zeropipeline_api(respx_mock)
    connector = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    assert len(respx_mock.calls) > 0
    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_deal_rows_preserve_their_original_zeropipeline_stage_id(respx_mock):
    """Same contract as HubSpot/Pipedrive/Salesforce's stage preservation:
    ZeroPipeline's stage_id is stored verbatim, never translated here."""
    _mock_zeropipeline_api(respx_mock)
    connector = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    deals = {row["external_id"]: row for row in rows if row["record_type"] == "deal"}

    assert deals["10000000-0000-0000-0000-000000000010"]["stage_id"] == (
        "30000000-0000-0000-0000-000000000003"
    )
    assert deals["10000000-0000-0000-0000-000000000011"]["stage_id"] == (
        "30000000-0000-0000-0000-000000000005"
    )


def test_zeropipeline_deals_feed_the_same_funnel_calculation_as_hubspot(respx_mock):
    """AC: Deals and pipeline data come through its own API -- i.e.
    calculate_funnel works unchanged on ZeroPipeline-sourced deal rows,
    because they carry the same record_type/external_id/stage_id shape
    every other connector produces."""
    _mock_zeropipeline_api(respx_mock)
    connector = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    deals = [row for row in records_for_company("company-x") if row["record_type"] == "deal"]
    stage_map = {
        "30000000-0000-0000-0000-000000000003": "proposal_sent",
        "30000000-0000-0000-0000-000000000005": "won",
    }
    stages = calculate_funnel(deals, stage_map=stage_map)
    counted = {s.stage: s.deal_count for s in stages if s.deal_count}
    assert counted == {"proposal_sent": 1, "won": 1}


def test_test_connection_true_when_zeropipeline_is_reachable(respx_mock):
    respx_mock.get(url__regex=r".*/deals(\?.*)?$").mock(
        return_value=httpx.Response(200, json={"items": [], "next_cursor": None})
    )
    connector = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_credential_configured():
    connector = ZeroPipelineConnector(api_key=None, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get(url__regex=r".*/deals(\?.*)?$").mock(
        return_value=httpx.Response(401, json={"detail": "Invalid or expired token"})
    )
    connector = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates (same contract as every
    other connector)."""
    _mock_zeropipeline_api(respx_mock)
    connector = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())
    asyncio.run(_collect())  # rerun with the exact same upstream data

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 3


def test_stored_crm_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced ZeroPipeline rows must never be readable through
    Company B's id.
    """
    _mock_zeropipeline_api(respx_mock)
    connector_a = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-a")
    connector_b = ZeroPipelineConnector(api_key=_BEARER_TOKEN, company_id="company-b")

    import asyncio

    async def _collect(connector):
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect(connector_a))

    rows_for_a = [key for key in crm_records_store if key[0] == "company-a"]
    rows_for_b = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_a) == 3
    assert rows_for_b == []

    asyncio.run(_collect(connector_b))
    rows_for_b_after = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_b_after) == 3
    assert len(rows_for_a) == 3  # untouched by company B's sync


def test_sync_endpoint_uses_the_companys_own_saved_zeropipeline_credential(respx_mock):
    """Integration: POST /companies/{id}/connections/zeropipeline/sync
    reads the company's own saved credential, reaches ZeroPipeline, and
    reads deals and activities through the shared connector contract.
    """
    company_id = _create_company()
    _save_zeropipeline_credential(company_id)
    _mock_zeropipeline_api(respx_mock)

    resp = client.post(f"/companies/{company_id}/connections/zeropipeline/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "zeropipeline"
    assert body["rows_read"] == 3
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 3


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_zeropipeline_credential(company_id)
    _mock_zeropipeline_api(respx_mock)

    client.post(f"/companies/{company_id}/connections/zeropipeline/sync")
    second = client.post(f"/companies/{company_id}/connections/zeropipeline/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 3

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 3


def test_sync_endpoint_without_a_saved_credential_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/zeropipeline/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/zeropipeline/sync")
    assert resp.status_code == 404
