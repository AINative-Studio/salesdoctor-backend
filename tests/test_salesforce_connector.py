"""SD-66: As a company, I want Salesforce connected, so that companies on
Salesforce are covered.

Acceptance criteria under test:
- It returns the same funnel data as HubSpot through the shared connector
  contract, read-only.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Salesforce call made is a GET against the
  REST/SOQL query endpoint)
- No AI arithmetic (this connector only reads and yields raw Salesforce
  objects; app.metrics.funnel does the counting, same as HubSpot)
- Row-level security test passes (company isolation of stored CRM rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.salesforce import SalesforceConnector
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

_INSTANCE_URL = "https://acme.my.salesforce.com"
_ACCESS_TOKEN = "00Dtest-token"
_CREDENTIAL_VALUE = f"{_INSTANCE_URL}|{_ACCESS_TOKEN}"

LEADS_PAGE = {
    "records": [
        {"Id": "00Q1", "Email": "a@example.com", "FirstName": "Ada"},
        {"Id": "00Q2", "Email": "b@example.com", "FirstName": "Bob"},
    ]
}

OPPORTUNITIES_PAGE = {
    "records": [
        {"Id": "006A", "Name": "Acme renewal", "StageName": "Proposal/Price Quote", "Amount": 5000},
        {"Id": "006B", "Name": "Beta expansion", "StageName": "Closed Won", "Amount": 9000},
    ]
}

EVENTS_PAGE = {
    "records": [
        {"Id": "00U1", "Subject": "Discovery call"},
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


def _save_salesforce_credential(company_id: str, value: str = _CREDENTIAL_VALUE) -> None:
    connection_credentials_store[(company_id, "salesforce")] = {
        "tool": "salesforce",
        "encrypted_value": encrypt_value(value),
        "masked_value": mask_value(value),
    }


def _mock_salesforce_api(respx_mock, access_token: str = _ACCESS_TOKEN):
    headers = {"Authorization": f"Bearer {access_token}"}
    respx_mock.get(
        url__regex=r".*/query\?q=.*Lead$",
        headers=headers,
    ).mock(return_value=httpx.Response(200, json=LEADS_PAGE))
    respx_mock.get(
        url__regex=r".*/query\?q=.*Opportunity$",
        headers=headers,
    ).mock(return_value=httpx.Response(200, json=OPPORTUNITIES_PAGE))
    respx_mock.get(
        url__regex=r".*/query\?q=.*Event$",
        headers=headers,
    ).mock(return_value=httpx.Response(200, json=EVENTS_PAGE))


def test_salesforce_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("salesforce") is SalesforceConnector


def test_fetch_rows_reads_leads_opportunities_and_events(respx_mock):
    """AC: returns the same shape of funnel-relevant data as HubSpot —
    leads, deals (opportunities) and meetings (events) — read-only."""
    _mock_salesforce_api(respx_mock)
    connector = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"lead", "deal", "meeting"}
    assert len(rows) == 5  # 2 leads + 2 opportunities + 1 event


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors — never write/create/update/delete."""
    _mock_salesforce_api(respx_mock)
    connector = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_deal_rows_preserve_their_original_salesforce_stage_name(respx_mock):
    """Same contract as HubSpot's dealstage preservation: Opportunity
    StageName is stored verbatim as stage_id, never translated here."""
    _mock_salesforce_api(respx_mock)
    connector = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    deals = {row["external_id"]: row for row in rows if row["record_type"] == "deal"}

    assert deals["006A"]["stage_id"] == "Proposal/Price Quote"
    assert deals["006B"]["stage_id"] == "Closed Won"


def test_salesforce_deals_feed_the_same_funnel_calculation_as_hubspot(respx_mock):
    """AC: It returns the same funnel data as HubSpot through the shared
    connector contract — i.e. calculate_funnel works unchanged on
    Salesforce-sourced deal rows, because they carry the same
    record_type/external_id/stage_id shape HubSpot's connector produces."""
    _mock_salesforce_api(respx_mock)
    connector = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    deals = [row for row in records_for_company("company-x") if row["record_type"] == "deal"]
    # A company's stage_map normalizes raw stage ids onto STANDARD_STAGES
    # the same way for every tool — calculate_funnel itself needs no
    # special-casing by tool, only this mapping differs per raw vocabulary.
    stage_map = {"Proposal/Price Quote": "proposal_sent", "Closed Won": "won"}
    stages = calculate_funnel(deals, stage_map=stage_map)
    counted = {s.stage: s.deal_count for s in stages if s.deal_count}
    assert counted == {"proposal_sent": 1, "won": 1}


def test_test_connection_true_when_salesforce_is_reachable(respx_mock):
    respx_mock.get(url__regex=r".*/query\?q=SELECT.*").mock(
        return_value=httpx.Response(200, json={"records": []})
    )
    connector = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_credential_configured():
    connector = SalesforceConnector(api_key=None, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_malformed_credential():
    """The vault stores one pasted string; a value with no '|' separator
    (missing instance URL) must fail safe, never crash."""
    connector = SalesforceConnector(api_key="just-a-token-no-instance-url", company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_credential_with_an_empty_access_token(respx_mock):
    """A credential with the '|' separator present but one side empty
    (e.g. the instance URL was saved with no access token) is a
    different malformed case than having no separator at all -- it must
    fail the same way, never crash or silently call Salesforce with a
    blank bearer token."""
    connector = SalesforceConnector(
        api_key="https://acme.my.salesforce.com|", company_id="company-x"
    )

    import asyncio

    assert asyncio.run(connector.test_connection()) is False
    assert len(respx_mock.calls) == 0


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get(url__regex=r".*/query\?q=SELECT.*").mock(
        return_value=httpx.Response(401, json=[{"message": "Session expired or invalid"}])
    )
    connector = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates (same contract as HubSpot)."""
    _mock_salesforce_api(respx_mock)
    connector = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-x")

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

    Company A's synced Salesforce rows must never be readable through
    Company B's id.
    """
    _mock_salesforce_api(respx_mock)
    connector_a = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-a")
    connector_b = SalesforceConnector(api_key=_CREDENTIAL_VALUE, company_id="company-b")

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


def test_sync_endpoint_uses_the_companys_own_saved_salesforce_credential(respx_mock):
    """Integration: POST /companies/{id}/connections/salesforce/sync reads
    the company's own saved credential, reaches Salesforce, and reads
    leads, opportunities and events through the shared connector contract.
    """
    company_id = _create_company()
    _save_salesforce_credential(company_id)
    _mock_salesforce_api(respx_mock)

    resp = client.post(f"/companies/{company_id}/connections/salesforce/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "salesforce"
    assert body["rows_read"] == 5
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_salesforce_credential(company_id)
    _mock_salesforce_api(respx_mock)

    client.post(f"/companies/{company_id}/connections/salesforce/sync")
    second = client.post(f"/companies/{company_id}/connections/salesforce/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 5

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 5


def test_sync_endpoint_without_a_saved_credential_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/salesforce/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/salesforce/sync")
    assert resp.status_code == 404
