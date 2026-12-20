"""SD-86: As a company, I want a ZeroBooks connector, so that expenses by
category flow in.

AC: Expenses by category are read through ZeroBooks' own API, read-only.
"""
import asyncio

import httpx

from app.auth.ainative_auth import require_ainative_user
from app.config import settings
from app.connectors.registry import CONNECTOR_REGISTRY
from app.connectors.zerobooks import ZeroBooksConnector
from app.main import app
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store
from app.stores.sync_runs import sync_runs_store

URL = "https://books.ainative.studio/api/v1/expenses"

PAGE1 = {"success": True, "data": [
    {"id": "e1", "expense_number": "EXP-202612-0001", "title": "Figma", "category": "software",
     "amount": "120.50", "currency": "USD", "expense_date": "2026-12-01", "status": "approved"},
    {"id": "e2", "expense_number": "EXP-202612-0002", "title": "Lunch", "category": "meals",
     "amount": "30.00", "currency": "USD", "expense_date": "2026-12-02", "status": "approved"},
], "pagination": {"page": 1, "limit": 2, "total": 3, "totalPages": 2}}
PAGE2 = {"success": True, "data": [
    {"id": "e3", "expense_number": "EXP-202612-0003", "title": "AWS", "category": "software",
     "amount": "75.00", "currency": "USD", "expense_date": "2026-12-03", "status": "approved"},
], "pagination": {"page": 2, "limit": 2, "total": 3, "totalPages": 2}}


def setup_function():
    companies_store.clear(); crm_records_store.clear(); sync_runs_store.clear()
    settings.ainative_api_key = "platform-key"
    app.dependency_overrides[require_ainative_user] = lambda: {"organization_id": "org-1"}


def teardown_function():
    settings.ainative_api_key = ""
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear(); crm_records_store.clear(); sync_runs_store.clear()


def _mock(respx_mock, status=200):
    def handler(request):
        if status != 200:
            return httpx.Response(status, json={})
        return httpx.Response(200, json=PAGE2 if request.url.params.get("page") == "2" else PAGE1)
    return respx_mock.get(URL).mock(side_effect=handler)


async def _collect(c):
    return [r async for r in c.fetch_rows()]


def test_registered():
    assert CONNECTOR_REGISTRY.get("zerobooks") is ZeroBooksConnector


def test_reads_all_pages_with_category_and_exact_amounts(respx_mock):
    route = _mock(respx_mock)
    rows = asyncio.run(_collect(ZeroBooksConnector(company_id="co-x")))
    assert [r["external_id"] for r in rows] == ["e1", "e2", "e3"]
    assert [r["category"] for r in rows] == ["software", "meals", "software"]
    assert [r["amount"] for r in rows] == ["120.50", "30.00", "75.00"]
    assert all(r["record_type"] == "expense" for r in rows)
    assert route.calls[0].request.headers["X-API-Key"] == "platform-key"


def test_only_get_requests(respx_mock):
    _mock(respx_mock)
    asyncio.run(_collect(ZeroBooksConnector(company_id="co-x")))
    assert respx_mock.calls and all(c.request.method == "GET" for c in respx_mock.calls)


def test_failure_raises_not_silently_empty(respx_mock):
    _mock(respx_mock, status=503)
    try:
        asyncio.run(_collect(ZeroBooksConnector(company_id="co-x")))
        raised = False
    except httpx.HTTPError:
        raised = True
    assert raised


def test_no_platform_key_raises_without_calling(respx_mock):
    settings.ainative_api_key = ""
    try:
        asyncio.run(_collect(ZeroBooksConnector(company_id="co-x")))
        raised = False
    except ValueError:
        raised = True
    assert raised and respx_mock.calls == []


def test_test_connection(respx_mock):
    _mock(respx_mock)
    assert asyncio.run(ZeroBooksConnector(company_id="c").test_connection()) is True
    settings.ainative_api_key = ""
    assert asyncio.run(ZeroBooksConnector(company_id="c").test_connection()) is False


def test_rerun_does_not_duplicate_and_rows_isolated(respx_mock):
    _mock(respx_mock)
    c = ZeroBooksConnector(company_id="co-a")
    asyncio.run(_collect(c)); asyncio.run(_collect(c))
    assert len([k for k in crm_records_store if k[0] == "co-a"]) == 3
    assert [k for k in crm_records_store if k[0] == "co-b"] == []
