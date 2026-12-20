"""SD-68: As a company, I want a QuickBooks connector, so that expenses by
category show.

AC: A sync reads expenses by category, read-only, using the platform
Ledger connection.

Credential shape: the SD-08 vault holds one string per tool, so the
QuickBooks credential is a JSON object {"realm_id": ..., "access_token":
...}. Real calls stay blocked until the Intuit app leaves Development keys
(core#7624); this suite mocks Intuit's API.
"""
import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.quickbooks import QuickBooksConnector
from app.connectors.registry import CONNECTOR_REGISTRY
from app.credential_vault import encrypt_value, mask_value
from app.main import app
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store
from app.stores.crm_records import crm_records_store
from app.stores.sync_runs import sync_runs_store

client = TestClient(app)

VERIFIED_USER = {
    "status": "READY", "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111", "project_id": "proj-1",
    "organization_id": "org-1", "auth_method": "api_key", "tier": "pro", "role": "user",
}

CRED = json.dumps({"realm_id": "9130", "access_token": "qb_token_123456"})
QUERY_URL = "https://quickbooks.api.intuit.com/v3/company/9130/query"

PURCHASES = {
    "QueryResponse": {
        "Purchase": [
            {"Id": "p1", "TxnDate": "2026-12-01", "Line": [
                {"Id": "1", "Amount": 120.5, "DetailType": "AccountBasedExpenseLineDetail",
                 "AccountBasedExpenseLineDetail": {"AccountRef": {"value": "7", "name": "Software"}}},
                {"Id": "2", "Amount": 30.0, "DetailType": "AccountBasedExpenseLineDetail",
                 "AccountBasedExpenseLineDetail": {"AccountRef": {"value": "8", "name": "Meals"}}},
            ]},
            {"Id": "p2", "TxnDate": "2026-12-02", "Line": [
                {"Id": "1", "Amount": 900.0, "DetailType": "AccountBasedExpenseLineDetail",
                 "AccountBasedExpenseLineDetail": {"AccountRef": {"value": "9", "name": "Payroll"}}},
            ]},
        ]
    }
}


def setup_function():
    companies_store.clear(); connection_credentials_store.clear()
    crm_records_store.clear(); sync_runs_store.clear()
    app.dependency_overrides[require_ainative_user] = lambda: VERIFIED_USER


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear(); connection_credentials_store.clear()
    crm_records_store.clear(); sync_runs_store.clear()


def _mock(respx_mock):
    return respx_mock.get(QUERY_URL, headers={"Authorization": "Bearer qb_token_123456"}).mock(
        return_value=httpx.Response(200, json=PURCHASES))


async def _collect(c):
    return [r async for r in c.fetch_rows()]


def test_registered():
    assert CONNECTOR_REGISTRY.get("quickbooks") is QuickBooksConnector


def test_reads_expenses_by_category(respx_mock):
    _mock(respx_mock)
    rows = asyncio.run(_collect(QuickBooksConnector(api_key=CRED, company_id="co-x")))
    by_cat = {r["category"]: r["amount"] for r in rows}
    assert by_cat == {"Software": 120.5, "Meals": 30.0, "Payroll": 900.0}
    assert {r["external_id"] for r in rows} == {"p1:1", "p1:2", "p2:1"}
    assert all(r["record_type"] == "expense" for r in rows)


def test_only_get_requests(respx_mock):
    _mock(respx_mock)
    asyncio.run(_collect(QuickBooksConnector(api_key=CRED, company_id="co-x")))
    assert respx_mock.calls and all(c.request.method == "GET" for c in respx_mock.calls)


def test_no_credential_raises_without_calling_intuit(respx_mock):
    try:
        asyncio.run(_collect(QuickBooksConnector(api_key=None, company_id="co-x")))
        raised = False
    except ValueError:
        raised = True
    assert raised and respx_mock.calls == []


def test_malformed_credential_raises_without_calling_intuit(respx_mock):
    try:
        asyncio.run(_collect(QuickBooksConnector(api_key="not-json", company_id="co-x")))
        raised = False
    except ValueError:
        raised = True
    assert raised and respx_mock.calls == []


def test_test_connection(respx_mock):
    respx_mock.get(QUERY_URL).mock(return_value=httpx.Response(200, json={"QueryResponse": {}}))
    assert asyncio.run(QuickBooksConnector(api_key=CRED, company_id="c").test_connection()) is True
    assert asyncio.run(QuickBooksConnector(api_key=None, company_id="c").test_connection()) is False
    assert asyncio.run(QuickBooksConnector(api_key="bad", company_id="c").test_connection()) is False


def test_test_connection_false_on_403(respx_mock):
    respx_mock.get(QUERY_URL).mock(return_value=httpx.Response(403))
    assert asyncio.run(QuickBooksConnector(api_key=CRED, company_id="c").test_connection()) is False


def test_rerun_does_not_duplicate(respx_mock):
    _mock(respx_mock)
    c = QuickBooksConnector(api_key=CRED, company_id="co-x")
    asyncio.run(_collect(c)); asyncio.run(_collect(c))
    assert len([k for k in crm_records_store if k[0] == "co-x"]) == 3


def test_rows_isolated_per_company(respx_mock):
    _mock(respx_mock)
    asyncio.run(_collect(QuickBooksConnector(api_key=CRED, company_id="co-a")))
    assert [k for k in crm_records_store if k[0] == "co-b"] == []
    assert len([k for k in crm_records_store if k[0] == "co-a"]) == 3


def test_sync_endpoint_uses_companys_own_credential(respx_mock):
    cid = client.post("/companies", json={"name": "Acme"}).json()["id"]
    connection_credentials_store[(cid, "quickbooks")] = {
        "tool": "quickbooks", "encrypted_value": encrypt_value(CRED), "masked_value": mask_value(CRED)}
    _mock(respx_mock)
    body = client.post(f"/companies/{cid}/connections/quickbooks/sync").json()
    assert body["rows_read"] == 3 and body["error"] is None
    assert len([k for k in crm_records_store if k[0] == cid]) == 3


def test_sync_endpoint_without_credential_reports_error():
    cid = client.post("/companies", json={"name": "Acme"}).json()["id"]
    body = client.post(f"/companies/{cid}/connections/quickbooks/sync").json()
    assert body["rows_read"] == 0 and body["error"] is not None
