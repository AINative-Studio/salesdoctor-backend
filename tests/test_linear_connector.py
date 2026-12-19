"""SD-91: As a company, I want Linear connected, so that onboarding tasks
and launch dates flow in.

Acceptance criteria under test:
- It reads tasks and launch dates through the shared connector contract,
  read-only.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Linear call made is a GraphQL query, never a
  mutation)
- No AI arithmetic
- Row-level security test passes (company isolation of stored task rows)

Linear's API (api.linear.app/graphql) is GraphQL, not REST -- unlike
HubSpot/Stripe/Zendesk's REST endpoints. This still fits the SD-11
BaseConnector contract unchanged: fetch_rows() is a transport-agnostic
async generator, so a single POST carrying a read-only `query` document is
just as valid a fetch_rows() body as a sequence of GETs. No change to
app/connectors/base.py or app/connectors/registry.py was needed.
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.linear import LinearConnector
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

_API_KEY = "lin_api_test_key_abc123"
_GRAPHQL_URL = "https://api.linear.app/graphql"

ISSUES_PAGE = {
    "data": {
        "issues": {
            "nodes": [
                {
                    "id": "issue-1",
                    "title": "Onboard Acme Inc",
                    "state": {"name": "In Progress"},
                    "dueDate": "2026-01-15",
                    "assignee": {"id": "user-9", "email": "owner@acme.com", "name": "Pat Owner"},
                    "description": "Call customer at 555-1234 to confirm go-live",
                },
                {
                    "id": "issue-2",
                    "title": "Launch Beta Corp",
                    "state": {"name": "Todo"},
                    "dueDate": "2026-02-01",
                    "assignee": None,
                    "description": None,
                },
            ],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        }
    }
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


def _save_linear_key(company_id: str, api_key: str = _API_KEY) -> None:
    connection_credentials_store[(company_id, "linear")] = {
        "tool": "linear",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_linear_api(respx_mock, payload: dict = None):
    respx_mock.post(_GRAPHQL_URL).mock(
        return_value=httpx.Response(200, json=payload or ISSUES_PAGE)
    )


def test_linear_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("linear") is LinearConnector


def test_fetch_rows_reads_tasks_and_launch_dates(respx_mock):
    """AC: It reads tasks and launch dates through the shared connector
    contract, read-only."""
    _mock_linear_api(respx_mock)
    connector = LinearConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    assert len(rows) == 2
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"task"}

    by_id = {row["external_id"]: row for row in rows}
    assert by_id["issue-1"]["title"] == "Onboard Acme Inc"
    assert by_id["issue-1"]["launch_date"] == "2026-01-15"
    assert by_id["issue-1"]["status"] == "In Progress"
    assert by_id["issue-2"]["launch_date"] == "2026-02-01"


def test_fetch_rows_only_ever_sends_a_read_only_query_never_a_mutation(respx_mock):
    """AC / DoD: Read-only connectors -- Linear's GraphQL API can run
    mutations over the same POST endpoint as queries, so this connector
    must be checked at the request-body level, not just the HTTP verb."""
    _mock_linear_api(respx_mock)
    connector = LinearConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    assert len(respx_mock.calls) >= 1
    for call in respx_mock.calls:
        assert call.request.method == "POST"
        import json as _json

        body = _json.loads(call.request.content)
        query_text = body.get("query", "")
        assert "mutation" not in query_text.lower()
        assert "query" in query_text.lower() or "issues" in query_text.lower()


def test_no_assignee_identity_or_free_text_description_is_stored(respx_mock):
    """Keeps this connector to account-level task fields only, same
    PII-minimization discipline as SD-65's Zendesk connector -- assignee
    identity and free-text descriptions are dropped before a row is
    yielded or stored.
    """
    _mock_linear_api(respx_mock)
    connector = LinearConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())

    forbidden_keys = {"assignee", "description"}
    for row in rows:
        assert forbidden_keys.isdisjoint(row.keys())
        for value in row.values():
            assert "555-1234" not in str(value)
            assert "owner@acme.com" not in str(value)


def test_test_connection_true_when_linear_is_reachable(respx_mock):
    _mock_linear_api(respx_mock)
    connector = LinearConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = LinearConnector(api_key=None, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_graphql_error_response(respx_mock):
    respx_mock.post(_GRAPHQL_URL).mock(
        return_value=httpx.Response(200, json={"errors": [{"message": "Authentication required"}]})
    )
    connector = LinearConnector(api_key="bad-key", company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_fetch_rows_raises_on_a_graphql_errors_body_mid_iteration(respx_mock):
    """fetch_rows() itself must not silently yield nothing on a GraphQL
    error body -- unlike test_connection(), which translates the same
    shape into a plain False, a sync actually iterating rows needs to see
    the failure as a real exception rather than an empty, misleadingly
    "successful" page."""
    respx_mock.post(_GRAPHQL_URL).mock(
        return_value=httpx.Response(200, json={"errors": [{"message": "rate limited"}]})
    )
    connector = LinearConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    try:
        asyncio.run(_collect())
        assert False, "expected a ValueError for a GraphQL errors body"
    except ValueError as exc:
        assert "Linear API error" in str(exc)


def test_fetch_rows_follows_pagination_across_multiple_pages(respx_mock):
    """AC: It reads tasks through the shared connector contract -- a
    company with more issues than fit in one GraphQL page must still get
    all of them, not just the first page."""
    page_one = {
        "data": {
            "issues": {
                "nodes": [
                    {
                        "id": "issue-1",
                        "title": "Onboard Acme Inc",
                        "state": {"name": "In Progress"},
                        "dueDate": "2026-01-15",
                        "assignee": None,
                        "description": None,
                    }
                ],
                "pageInfo": {"hasNextPage": True, "endCursor": "cursor-abc"},
            }
        }
    }
    page_two = {
        "data": {
            "issues": {
                "nodes": [
                    {
                        "id": "issue-2",
                        "title": "Launch Beta Corp",
                        "state": {"name": "Todo"},
                        "dueDate": "2026-02-01",
                        "assignee": None,
                        "description": None,
                    }
                ],
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
        }
    }
    route = respx_mock.post(_GRAPHQL_URL)
    route.side_effect = [
        httpx.Response(200, json=page_one),
        httpx.Response(200, json=page_two),
    ]
    connector = LinearConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())

    assert {row["external_id"] for row in rows} == {"issue-1", "issue-2"}
    assert len(route.calls) == 2
    import json as _json

    second_request_body = _json.loads(route.calls[1].request.content)
    assert second_request_body.get("variables", {}).get("after") == "cursor-abc"


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: implicit idempotency, same convention as every other connector
    in this contract -- a rerun with the same upstream id overwrites in
    place rather than appending a duplicate."""
    _mock_linear_api(respx_mock)
    connector = LinearConnector(api_key=_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())
    asyncio.run(_collect())

    stored = {key: value for key, value in crm_records_store.items() if key[0] == "company-x"}
    assert len(stored) == 2


def test_stored_task_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes."""
    _mock_linear_api(respx_mock)
    connector_a = LinearConnector(api_key=_API_KEY, company_id="company-a")
    connector_b = LinearConnector(api_key=_API_KEY, company_id="company-b")

    import asyncio

    async def _collect(connector):
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect(connector_a))

    rows_for_a = [key for key in crm_records_store if key[0] == "company-a"]
    rows_for_b = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_a) == 2
    assert rows_for_b == []

    asyncio.run(_collect(connector_b))
    rows_for_b_after = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_b_after) == 2
    assert len(rows_for_a) == 2  # untouched by company B's sync


def test_sync_endpoint_uses_the_companys_own_saved_linear_key(respx_mock):
    """Integration: POST /companies/{id}/connections/linear/sync reads the
    company's own saved credential, reaches Linear, and reads tasks and
    launch dates through the shared connector contract.
    """
    company_id = _create_company()
    _save_linear_key(company_id)
    _mock_linear_api(respx_mock)

    resp = client.post(f"/companies/{company_id}/connections/linear/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "linear"
    assert body["rows_read"] == 2
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_linear_key(company_id)
    _mock_linear_api(respx_mock)

    client.post(f"/companies/{company_id}/connections/linear/sync")
    second = client.post(f"/companies/{company_id}/connections/linear/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 2

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/linear/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/linear/sync")
    assert resp.status_code == 404
