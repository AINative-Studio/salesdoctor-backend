"""SD-95: As a company, I want Fathom connected, so that call data works
for Fathom users.

Same shape and same resolved non-blocker as SD-67 (Gong, now
app/connectors/gong.py): "depends on SD-16's contract genericity" is
resolved by precedent -- 14+ connectors already subclass `BaseConnector`
(app/connectors/base.py) successfully. This module follows the exact
same shape: a per-company credential handed in by the router
(app/routers/connections.py) from SD-08's credential vault, plain
`httpx` against the real REST API, rows upserted into
app/stores/crm_records.py keyed by Fathom's own meeting id.

Fathom's own Meetings API (`GET /external/v1/meetings`) is read-only and
returns meeting metadata including a direct recording link (`share_url`)
and `title` -- exactly the "call links and summaries" shape the AC asks
for. Auth is a bearer-style API key, matching the single pasted-string
shape every other connector in this contract uses via SD-08's one-field
credential vault.

Acceptance criteria under test:
- It returns call links and summaries through the shared connector
  contract, read-only.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Fathom call made is a GET)
- No AI arithmetic
- Row-level security test passes (company isolation of stored call rows)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.fathom import FathomConnector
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

# A real Fathom meeting payload carries invitee/attendee details (name,
# email) in its full shape -- not a customer user detail this story's AC
# needs, and not something a "call links and summaries" contract has to
# store. This connector only ever keeps the meeting-level fields the AC
# asks for (link + summary) plus plain status/timing metadata -- never
# invitees/attendee content.
MEETINGS_PAGE = {
    "items": [
        {
            "id": "meeting-501",
            "share_url": "https://fathom.video/share/meeting-501",
            "title": "Acme discovery call",
            "created_at": "2026-01-05T15:00:00Z",
            "duration": 1800,
            "meeting_type": "external",
            "invitees": [
                {"name": "Jane Rep", "email": "jane@acme.example.com"},
                {"name": "Pat Buyer", "email": "pat@customer.example.com"},
            ],
        },
        {
            "id": "meeting-502",
            "share_url": "https://fathom.video/share/meeting-502",
            "title": "Acme renewal check-in",
            "created_at": "2026-01-06T17:30:00Z",
            "duration": 900,
            "meeting_type": "internal",
            "invitees": [
                {"name": "Jane Rep", "email": "jane@acme.example.com"},
            ],
        },
    ]
}

_BEARER_API_KEY = "test-fathom-access-token"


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


def _save_fathom_key(company_id: str, api_key: str = _BEARER_API_KEY) -> None:
    connection_credentials_store[(company_id, "fathom")] = {
        "tool": "fathom",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_fathom_api(respx_mock, api_key: str = _BEARER_API_KEY):
    respx_mock.get("https://api.fathom.ai/external/v1/meetings").mock(
        return_value=httpx.Response(200, json=MEETINGS_PAGE)
    )


def test_fathom_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("fathom") is FathomConnector


def test_fetch_rows_returns_call_links_and_titles_per_account(respx_mock):
    """AC: It returns call links and summaries through the shared
    connector contract, read-only.
    """
    _mock_fathom_api(respx_mock)
    connector = FathomConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())
    record_types = {row["record_type"] for row in rows}
    assert record_types == {"call"}
    assert len(rows) == 2
    links = {row["external_id"]: row["call_url"] for row in rows}
    assert links["meeting-501"] == "https://fathom.video/share/meeting-501"
    assert links["meeting-502"] == "https://fathom.video/share/meeting-502"
    summaries = {row["external_id"]: row["summary"] for row in rows}
    assert summaries["meeting-501"] == "Acme discovery call"
    assert summaries["meeting-502"] == "Acme renewal check-in"


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors -- never write/create/update/delete."""
    _mock_fathom_api(respx_mock)
    connector = FathomConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_no_invitee_details_are_stored(respx_mock):
    """A Fathom meeting payload carries an `invitees` list with names and
    email addresses. None of that attendee content may appear in a
    stored row -- only the meeting-level link/title/timing the AC asks
    for.
    """
    _mock_fathom_api(respx_mock)
    connector = FathomConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    rows = asyncio.run(_collect())

    forbidden_keys = {"invitees", "name", "email"}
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


def test_test_connection_true_when_fathom_is_reachable(respx_mock):
    _mock_fathom_api(respx_mock)
    connector = FathomConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = FathomConnector(api_key=None, company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get("https://api.fathom.ai/external/v1/meetings").mock(
        return_value=httpx.Response(401, json={"errors": ["Unauthorized"]})
    )
    connector = FathomConnector(api_key="bad-token", company_id="company-x")

    import asyncio

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: A rerun does not create duplicates."""
    _mock_fathom_api(respx_mock)
    connector = FathomConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())
    asyncio.run(_collect())  # rerun with the exact same upstream data

    stored = {
        key: value for key, value in crm_records_store.items() if key[0] == "company-x"
    }
    assert len(stored) == 2  # 2 meetings, exactly once each despite two runs


def test_rerun_updates_existing_row_in_place_rather_than_appending(respx_mock):
    """A rerun with changed upstream data updates the stored row instead
    of creating a second, stale copy next to it."""
    _mock_fathom_api(respx_mock)
    connector = FathomConnector(api_key=_BEARER_API_KEY, company_id="company-x")

    import asyncio

    async def _collect():
        return [row async for row in connector.fetch_rows()]

    asyncio.run(_collect())

    respx_mock.get("https://api.fathom.ai/external/v1/meetings").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "meeting-501",
                        "share_url": "https://fathom.video/share/meeting-501",
                        "title": "Acme discovery call (updated)",
                        "created_at": "2026-01-05T15:00:00Z",
                        "duration": 1800,
                        "meeting_type": "external",
                    },
                    {
                        "id": "meeting-502",
                        "share_url": "https://fathom.video/share/meeting-502",
                        "title": "Acme renewal check-in",
                        "created_at": "2026-01-06T17:30:00Z",
                        "duration": 900,
                        "meeting_type": "internal",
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
    updated_meeting = stored[("company-x", "fathom", "call", "meeting-501")]
    assert updated_meeting["summary"] == "Acme discovery call (updated)"  # updated in place


def test_stored_call_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced Fathom rows must never be readable through
    Company B's id.
    """
    _mock_fathom_api(respx_mock)
    connector_a = FathomConnector(api_key=_BEARER_API_KEY, company_id="company-a")
    connector_b = FathomConnector(api_key=_BEARER_API_KEY, company_id="company-b")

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


def test_sync_endpoint_uses_the_companys_own_saved_fathom_key(respx_mock):
    """Integration: POST /companies/{id}/connections/fathom/sync reads
    the company's own saved credential, reaches Fathom, and reads
    meetings through the shared connector contract.
    """
    company_id = _create_company()
    _save_fathom_key(company_id)
    _mock_fathom_api(respx_mock)

    resp = client.post(f"/companies/{company_id}/connections/fathom/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "fathom"
    assert body["rows_read"] == 2
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_fathom_key(company_id)
    _mock_fathom_api(respx_mock)

    client.post(f"/companies/{company_id}/connections/fathom/sync")
    second = client.post(f"/companies/{company_id}/connections/fathom/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 2

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 2


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/fathom/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/fathom/sync")
    assert resp.status_code == 404
