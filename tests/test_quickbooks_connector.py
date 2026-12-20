"""SD-68: As a company, I want a QuickBooks connector, so that expenses by
category show.

AC: A sync reads expenses by category, read-only, using the platform
Ledger connection.

The connector calls core's Ledger breakdowns endpoint
(GET /api/v1/ledger/kpis/breakdowns?type=expense&group_by=category_id),
which reads the QuickBooks data core's Ledger connection already syncs and
refreshes tokens for. No QuickBooks credential is held here.
"""
import asyncio
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.config import settings
from app.connectors.quickbooks import QuickBooksConnector
from app.connectors.registry import CONNECTOR_REGISTRY
from app.main import app
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store
from app.stores.sync_runs import sync_runs_store

client = TestClient(app)

VERIFIED_USER = {
    "status": "READY", "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111", "project_id": "proj-1",
    "organization_id": "org-1", "auth_method": "api_key", "tier": "pro", "role": "user",
}

URL = "https://api.ainative.studio/api/v1/ledger/kpis/breakdowns"

BREAKDOWN = {
    "type": "expense",
    "organization_id": "org-1",
    "data": [
        {"category_id": "c1", "category_name": "Software", "expense_amount": 120.5,
         "transaction_count": 3, "period_id": "2026-12"},
        {"category_id": "c2", "category_name": "Meals", "expense_amount": 30.0,
         "transaction_count": 1, "period_id": "2026-12"},
        {"category_id": "c3", "category_name": "Payroll", "expense_amount": 900.0,
         "transaction_count": 2, "period_id": "2026-12"},
    ],
}


def setup_function():
    companies_store.clear(); crm_records_store.clear(); sync_runs_store.clear()
    settings.ainative_api_key = "platform-key"
    app.dependency_overrides[require_ainative_user] = lambda: VERIFIED_USER


def teardown_function():
    settings.ainative_api_key = ""
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear(); crm_records_store.clear(); sync_runs_store.clear()


def _mock(respx_mock, status=200):
    return respx_mock.get(URL).mock(return_value=httpx.Response(status, json=BREAKDOWN))


async def _collect(c):
    return [r async for r in c.fetch_rows()]


def test_registered():
    assert CONNECTOR_REGISTRY.get("quickbooks") is QuickBooksConnector


def test_reads_expenses_by_category_from_the_platform_ledger(respx_mock):
    route = _mock(respx_mock)
    rows = asyncio.run(_collect(QuickBooksConnector(company_id="co-x")))
    assert {r["category"]: r["amount"] for r in rows} == {
        "Software": 120.5, "Meals": 30.0, "Payroll": 900.0}
    assert {r["external_id"] for r in rows} == {"c1:2026-12", "c2:2026-12", "c3:2026-12"}
    assert all(r["record_type"] == "expense" for r in rows)
    req = route.calls[0].request
    assert req.url.params["type"] == "expense"
    assert req.url.params["group_by"] == "category_id"
    assert req.headers["X-API-Key"] == "platform-key"


def test_only_get_requests(respx_mock):
    _mock(respx_mock)
    asyncio.run(_collect(QuickBooksConnector(company_id="co-x")))
    assert respx_mock.calls and all(c.request.method == "GET" for c in respx_mock.calls)


def test_ledger_failure_raises_not_silently_empty(respx_mock):
    _mock(respx_mock, status=503)
    try:
        asyncio.run(_collect(QuickBooksConnector(company_id="co-x")))
        raised = False
    except httpx.HTTPError:
        raised = True
    assert raised


def test_no_platform_key_raises_without_calling_core(respx_mock):
    settings.ainative_api_key = ""
    try:
        asyncio.run(_collect(QuickBooksConnector(company_id="co-x")))
        raised = False
    except ValueError:
        raised = True
    assert raised and respx_mock.calls == []


def test_test_connection(respx_mock):
    _mock(respx_mock)
    assert asyncio.run(QuickBooksConnector(company_id="c").test_connection()) is True


def test_test_connection_false_without_key_or_on_error(respx_mock):
    _mock(respx_mock, status=401)
    assert asyncio.run(QuickBooksConnector(company_id="c").test_connection()) is False
    settings.ainative_api_key = ""
    assert asyncio.run(QuickBooksConnector(company_id="c").test_connection()) is False


def test_rerun_does_not_duplicate(respx_mock):
    _mock(respx_mock)
    c = QuickBooksConnector(company_id="co-x")
    asyncio.run(_collect(c)); asyncio.run(_collect(c))
    assert len([k for k in crm_records_store if k[0] == "co-x"]) == 3


def test_rows_isolated_per_company(respx_mock):
    _mock(respx_mock)
    asyncio.run(_collect(QuickBooksConnector(company_id="co-a")))
    assert [k for k in crm_records_store if k[0] == "co-b"] == []
    assert len([k for k in crm_records_store if k[0] == "co-a"]) == 3


def test_sync_endpoint_reads_through_the_platform_ledger(respx_mock):
    cid = client.post("/companies", json={"name": "Acme"}).json()["id"]
    _mock(respx_mock)
    body = client.post(f"/companies/{cid}/connections/quickbooks/sync").json()
    assert body["tool"] == "quickbooks" and body["rows_read"] == 3 and body["error"] is None
    assert len([k for k in crm_records_store if k[0] == cid]) == 3


def test_sync_endpoint_reports_error_when_ledger_unavailable(respx_mock):
    cid = client.post("/companies", json={"name": "Acme"}).json()["id"]
    _mock(respx_mock, status=503)
    body = client.post(f"/companies/{cid}/connections/quickbooks/sync").json()
    assert body["rows_read"] == 0 and body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    assert client.post(f"/companies/{uuid.uuid4()}/connections/quickbooks/sync").status_code == 404
