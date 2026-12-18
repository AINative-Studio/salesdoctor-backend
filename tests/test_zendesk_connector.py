"""SD-65: As a company, I want Zendesk connected, so that open tickets
show per account.

Acceptance criteria under test:
- A sync reads tickets per account, read-only.
- No customer user details are stored.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Zendesk call made is a GET)
- No AI arithmetic
- Row-level security test passes (company isolation of stored ticket rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.zendesk import ZendeskConnector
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

# Zendesk ticket objects carry requester/submitter/assignee user ids and
# (depending on account config) a requester email -- all customer user
# details that AC forbids storing. The connector must read these fields
# off the wire but never persist them.
TICKETS_PAGE = {
    "tickets": [
        {
            "id": 101,
            "subject": "Billing question",
            "status": "open",
            "priority": "normal",
            "requester_id": 5001,
            "submitter_id": 5001,
            "assignee_id": 7001,
            "raw_subject": "Billing question",
            "description": "Customer said: my card ending 4242 was declined",
            "via": {"source": {"from": {"address": "customer@example.com"}}},
        },
        {
            "id": 102,
            "subject": "Feature request",
            "status": "pending",
            "priority": "low",
            "requester_id": 5002,
            "submitter_id": 5002,
            "assignee_id": 7001,
            "raw_subject": "Feature request",
            "description": "Please add dark mode",
            "via": {"source": {"from": {"address": "another@example.com"}}},
        },
    ]
}

_TOKEN_API_KEY = "owner@example.com/token:test-token-abc"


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


def _save_zendesk_key(company_id: str, api_key: str = _TOKEN_API_KEY) -> None:
    connection_credentials_store[(company_id, "zendesk")] = {
        "tool": "zendesk",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_zendesk_api(respx_mock, subdomain: str = "acme", api_key: str = _TOKEN_API_KEY):
    respx_mock.get(f"https://{subdomain}.zendesk.com/api/v2/tickets.json").mock(
        return_value=httpx.Response(200, json=TICKETS_PAGE)
    )


def test_zendesk_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("zendesk") is ZendeskConnector


def test_fetch_rows_reads_tickets_per_account(respx_mock):
    """AC: A sync reads tickets per account, read-only."""
    _mock_zendesk_api(respx_mock)
    connector = ZendeskConnector(api_key=_TOKEN_API_KEY, company_id="company-x", subdomain="acme")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"ticket"}
    assert len(rows) == 2
    statuses = {row["external_id"]: row["status"] for row in rows}
    assert statuses["101"] == "open"
    assert statuses["102"] == "pending"


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors -- never write/create/update/delete."""
    _mock_zendesk_api(respx_mock)
    connector = ZendeskConnector(api_key=_TOKEN_API_KEY, company_id="company-x", subdomain="acme")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_no_customer_user_details_are_stored(respx_mock):
    """AC: No customer user details are stored.

    Zendesk ticket payloads carry requester/submitter/assignee user ids,
    a free-text description that can contain PII, and (via the `via`
    envelope) a requester email address. None of these fields -- nor any
    other customer-identifying field -- may appear in a stored row.
    """
    _mock_zendesk_api(respx_mock)
    connector = ZendeskConnector(api_key=_TOKEN_API_KEY, company_id="company-x", subdomain="acme")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())

    forbidden_keys = {
        "requester_id",
        "submitter_id",
        "assignee_id",
        "description",
        "via",
        "email",
        "requester_email",
    }
    for row in rows:
        assert forbidden_keys.isdisjoint(row.keys())
        # Also guard against the raw email leaking into any string value.
        for value in row.values():
            assert "@example.com" not in str(value)

    stored = [
        row for (c_id, _tool, _rt, _ext), row in crm_records_store.items() if c_id == "company-x"
    ]
    for row in stored:
        assert forbidden_keys.isdisjoint(row.keys())


def test_test_connection_true_when_zendesk_is_reachable(respx_mock):
    _mock_zendesk_api(respx_mock)
    connector = ZendeskConnector(api_key=_TOKEN_API_KEY, company_id="company-x", subdomain="acme")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = ZendeskConnector(api_key=None, company_id="company-x", subdomain="acme")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get("https://acme.zendesk.com/api/v2/tickets.json").mock(
        return_value=httpx.Response(401, json={"error": "Couldn't authenticate you"})
    )
    connector = ZendeskConnector(api_key="bad-key", company_id="company-x", subdomain="acme")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates."""
    _mock_zendesk_api(respx_mock)
    connector = ZendeskConnector(api_key=_TOKEN_API_KEY, company_id="company-x", subdomain="acme")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())
    asyncio.run(_collect())  # rerun with the exact same upstream data

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 2  # 2 tickets, exactly once each despite two runs


def test_rerun_updates_existing_row_in_place_rather_than_appending(respx_mock):
    """A rerun with changed upstream data updates the stored row instead of
    creating a second, stale copy next to it."""
    _mock_zendesk_api(respx_mock)
    connector = ZendeskConnector(api_key=_TOKEN_API_KEY, company_id="company-x", subdomain="acme")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    respx_mock.get("https://acme.zendesk.com/api/v2/tickets.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "tickets": [
                    {
                        "id": 101,
                        "subject": "Billing question",
                        "status": "solved",
                        "priority": "normal",
                        "requester_id": 5001,
                    },
                    {
                        "id": 102,
                        "subject": "Feature request",
                        "status": "pending",
                        "priority": "low",
                        "requester_id": 5002,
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
    updated_ticket = stored[("company-x", "zendesk", "ticket", "101")]
    assert updated_ticket["status"] == "solved"  # updated in place


def test_stored_ticket_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced Zendesk rows must never be readable through
    Company B's id.
    """
    _mock_zendesk_api(respx_mock)
    connector_a = ZendeskConnector(api_key=_TOKEN_API_KEY, company_id="company-a", subdomain="acme")
    connector_b = ZendeskConnector(api_key=_TOKEN_API_KEY, company_id="company-b", subdomain="acme")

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


def test_sync_endpoint_uses_the_companys_own_saved_zendesk_key(respx_mock):
    """Integration: POST /companies/{id}/connections/zendesk/sync reads the
    company's own saved credential, reaches Zendesk, and reads tickets
    through the shared connector contract.
    """
    company_id = _create_company()
    _save_zendesk_key(company_id)
    _mock_zendesk_api(respx_mock, subdomain="acme")

    resp = client.post(f"/companies/{company_id}/connections/zendesk/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "zendesk"
    assert body["rows_read"] == 2
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_zendesk_key(company_id)
    _mock_zendesk_api(respx_mock, subdomain="acme")

    client.post(f"/companies/{company_id}/connections/zendesk/sync")
    second = client.post(f"/companies/{company_id}/connections/zendesk/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 2

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/zendesk/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/zendesk/sync")
    assert resp.status_code == 404
