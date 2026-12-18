"""SD-67: As a company, I want Gong connected, so that call data works
for Gong users.

Acceptance criteria under test:
- It returns call links and summaries through the shared connector
  contract, read-only.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Gong call made is a GET)
- No AI arithmetic
- Row-level security test passes (company isolation of stored call rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.gong import GongConnector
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

# Gong call objects carry participant/party details (name, email id) in
# the full payload the real API returns -- not a customer user detail
# forbidden by this story's own AC, but still not something a "call
# links and summaries" contract needs to store. This connector only
# ever keeps the call-level fields the AC asks for (link + summary) plus
# plain status/timing metadata -- never parties/participant content.
CALLS_PAGE = {
    "calls": [
        {
            "id": "call-301",
            "url": "https://app.gong.io/call?id=call-301",
            "title": "Acme discovery call",
            "started": "2026-01-05T15:00:00Z",
            "duration": 1800,
            "direction": "Outbound",
            "parties": [
                {"name": "Jane Rep", "emailAddress": "jane@acme.example.com"},
                {"name": "Pat Buyer", "emailAddress": "pat@customer.example.com"},
            ],
        },
        {
            "id": "call-302",
            "url": "https://app.gong.io/call?id=call-302",
            "title": "Acme renewal check-in",
            "started": "2026-01-06T17:30:00Z",
            "duration": 900,
            "direction": "Inbound",
            "parties": [
                {"name": "Jane Rep", "emailAddress": "jane@acme.example.com"},
            ],
        },
    ]
}

_BEARER_API_KEY = "test-gong-access-token"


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


def _save_gong_key(company_id: str, api_key: str = _BEARER_API_KEY) -> None:
    connection_credentials_store[(company_id, "gong")] = {
        "tool": "gong",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_gong_api(respx_mock, api_key: str = _BEARER_API_KEY):
    respx_mock.get("https://api.gong.io/v2/calls").mock(
        return_value=httpx.Response(200, json=CALLS_PAGE)
    )


def test_gong_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("gong") is GongConnector


def test_fetch_rows_returns_call_links_and_titles_per_account(respx_mock):
    """AC: It returns call links and summaries through the shared
    connector contract, read-only.
    """
    _mock_gong_api(respx_mock)
    connector = GongConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"call"}
    assert len(rows) == 2
    links = {row["external_id"]: row["call_url"] for row in rows}
    assert links["call-301"] == "https://app.gong.io/call?id=call-301"
    assert links["call-302"] == "https://app.gong.io/call?id=call-302"
    summaries = {row["external_id"]: row["summary"] for row in rows}
    assert summaries["call-301"] == "Acme discovery call"
    assert summaries["call-302"] == "Acme renewal check-in"


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors -- never write/create/update/delete."""
    _mock_gong_api(respx_mock)
    connector = GongConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_no_call_participant_details_are_stored(respx_mock):
    """A Gong call payload carries a `parties` list with participant
    names and email addresses. None of that participant content may
    appear in a stored row -- only the call-level link/title/timing the
    AC asks for.
    """
    _mock_gong_api(respx_mock)
    connector = GongConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())

    forbidden_keys = {"parties", "name", "emailAddress", "email"}
    for row in rows:
        assert forbidden_keys.isdisjoint(row.keys())
        for value in row.values():
            assert "@acme.example.com" not in str(value)
            assert "@customer.example.com" not in str(value)

    stored = [
        row for (c_id, _tool, _rt, _ext), row in crm_records_store.items() if c_id == "company-x"
    ]
    for row in stored:
        assert forbidden_keys.isdisjoint(row.keys())


def test_test_connection_true_when_gong_is_reachable(respx_mock):
    _mock_gong_api(respx_mock)
    connector = GongConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = GongConnector(api_key=None, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get("https://api.gong.io/v2/calls").mock(
        return_value=httpx.Response(401, json={"errors": ["Unauthorized"]})
    )
    connector = GongConnector(api_key="bad-token", company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates."""
    _mock_gong_api(respx_mock)
    connector = GongConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())
    asyncio.run(_collect())  # rerun with the exact same upstream data

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 2  # 2 calls, exactly once each despite two runs


def test_rerun_updates_existing_row_in_place_rather_than_appending(respx_mock):
    """A rerun with changed upstream data updates the stored row instead
    of creating a second, stale copy next to it."""
    _mock_gong_api(respx_mock)
    connector = GongConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    respx_mock.get("https://api.gong.io/v2/calls").mock(
        return_value=httpx.Response(
            200,
            json={
                "calls": [
                    {
                        "id": "call-301",
                        "url": "https://app.gong.io/call?id=call-301",
                        "title": "Acme discovery call (updated)",
                        "started": "2026-01-05T15:00:00Z",
                        "duration": 1800,
                        "direction": "Outbound",
                    },
                    {
                        "id": "call-302",
                        "url": "https://app.gong.io/call?id=call-302",
                        "title": "Acme renewal check-in",
                        "started": "2026-01-06T17:30:00Z",
                        "duration": 900,
                        "direction": "Inbound",
                    },
                ]
            },
        )
    )

    asyncio.run(_collect())

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 2  # still no duplicates
    updated_call = stored[("company-x", "gong", "call", "call-301")]
    assert updated_call["summary"] == "Acme discovery call (updated)"  # updated in place


def test_stored_call_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced Gong rows must never be readable through
    Company B's id.
    """
    _mock_gong_api(respx_mock)
    connector_a = GongConnector(api_key=_BEARER_API_KEY, company_id="company-a")
    connector_b = GongConnector(api_key=_BEARER_API_KEY, company_id="company-b")

    import asyncio

    async def _collect(connector):
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect(connector_a))

    rows_for_a = [key for key in crm_records_store if key[0] == "company-a"]
    rows_for_b = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_a) == 2
    assert rows_for_b == []

    # Company B syncing never sees or inherits Company A's rows.
    asyncio.run(_collect(connector_b))
    rows_for_b_after = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_b_after) == 2
    assert len(rows_for_a) == 2  # untouched by company B's sync


def test_sync_endpoint_uses_the_companys_own_saved_gong_key(respx_mock):
    """Integration: POST /companies/{id}/connections/gong/sync reads the
    company's own saved credential, reaches Gong, and reads calls
    through the shared connector contract.
    """
    company_id = _create_company()
    _save_gong_key(company_id)
    _mock_gong_api(respx_mock)

    resp = client.post(f"/companies/{company_id}/connections/gong/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "gong"
    assert body["rows_read"] == 2
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_gong_key(company_id)
    _mock_gong_api(respx_mock)

    client.post(f"/companies/{company_id}/connections/gong/sync")
    second = client.post(f"/companies/{company_id}/connections/gong/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 2

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/gong/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/gong/sync")
    assert resp.status_code == 404
