"""SD-15: As a company, I want a Stripe connector, so that subscriptions,
revenue and churn flow in.

Acceptance criteria under test:
- A sync reads subscriptions and revenue with a read-only key.
- It reuses the existing Stripe connection from the platform (SD-08's
  credential vault, scoped by company_id).
- A rerun does not create duplicates.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Stripe call made is a GET)
- No AI arithmetic
- Row-level security test passes (company isolation of stored rows)
"""
import asyncio
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.registry import CONNECTOR_REGISTRY
from app.connectors.stripe_connector import StripeConnector
from app.credential_vault import encrypt_value, mask_value
from app.main import app
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store
from app.stores.crm_records import crm_records_store
from app.stores.sync_runs import sync_runs_store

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

SUBSCRIPTIONS_PAGE = {
    "object": "list",
    "data": [
        {"id": "sub_1", "object": "subscription", "status": "active", "customer": "cus_1"},
        {"id": "sub_2", "object": "subscription", "status": "active", "customer": "cus_2"},
    ],
    "has_more": False,
}

CHARGES_PAGE = {
    "object": "list",
    "data": [
        {"id": "ch_1", "object": "charge", "amount": 2000, "currency": "usd", "paid": True},
        {"id": "ch_2", "object": "charge", "amount": 5000, "currency": "usd", "paid": True},
    ],
    "has_more": False,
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


def _save_stripe_key(company_id: str, api_key: str = "rk_test_readonly_123456") -> None:
    connection_credentials_store[(company_id, "stripe")] = {
        "tool": "stripe",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def _mock_stripe_api(respx_mock, api_key: str = "rk_test_readonly_123456"):
    respx_mock.get(
        "https://api.stripe.com/v1/subscriptions",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=SUBSCRIPTIONS_PAGE))
    respx_mock.get(
        "https://api.stripe.com/v1/charges",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=CHARGES_PAGE))


async def _collect(connector: StripeConnector) -> list[dict]:
    return [row async for row in connector.fetch_rows()]


def test_stripe_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("stripe") is StripeConnector


def test_fetch_rows_reads_subscriptions_and_revenue_with_the_readonly_key(respx_mock):
    """AC: 'A sync reads subscriptions and revenue with a read-only key.'"""
    _mock_stripe_api(respx_mock)
    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    rows = asyncio.run(_collect(connector))
    record_types = {row["record_type"] for row in rows}

    assert record_types == {"subscription", "revenue"}
    assert len(rows) == 4  # 2 subscriptions + 2 charges
    subscription_ids = {row["external_id"] for row in rows if row["record_type"] == "subscription"}
    revenue_ids = {row["external_id"] for row in rows if row["record_type"] == "revenue"}
    assert subscription_ids == {"sub_1", "sub_2"}
    assert revenue_ids == {"ch_1", "ch_2"}


def test_fetch_rows_follows_pagination_across_multiple_pages(respx_mock):
    """AC: 'A sync reads subscriptions and revenue with a read-only key'
    -- a company with more than one page of subscriptions must still get
    all of them, not just the first 100."""
    subscriptions_page_one = {
        "object": "list",
        "data": [{"id": "sub_1", "object": "subscription", "status": "active", "customer": "cus_1"}],
        "has_more": True,
    }
    subscriptions_page_two = {
        "object": "list",
        "data": [{"id": "sub_2", "object": "subscription", "status": "active", "customer": "cus_2"}],
        "has_more": False,
    }
    sub_route = respx_mock.get(
        "https://api.stripe.com/v1/subscriptions",
        headers={"Authorization": "Bearer rk_test_readonly_123456"},
    )
    sub_route.side_effect = [
        httpx.Response(200, json=subscriptions_page_one),
        httpx.Response(200, json=subscriptions_page_two),
    ]
    respx_mock.get(
        "https://api.stripe.com/v1/charges",
        headers={"Authorization": "Bearer rk_test_readonly_123456"},
    ).mock(return_value=httpx.Response(200, json=CHARGES_PAGE))

    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    rows = asyncio.run(_collect(connector))

    subscription_ids = {row["external_id"] for row in rows if row["record_type"] == "subscription"}
    assert subscription_ids == {"sub_1", "sub_2"}
    assert len(sub_route.calls) == 2
    second_request_params = dict(sub_route.calls[1].request.url.params)
    assert second_request_params["starting_after"] == "sub_1"


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """AC / DoD: Read-only connectors — never write/create/update/delete."""
    _mock_stripe_api(respx_mock)
    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    asyncio.run(_collect(connector))

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_fetch_rows_rejects_a_live_secret_key_never_calls_stripe(respx_mock):
    """DoD: Read-only connectors. A live `sk_...` secret key must never be
    used to call Stripe — fail closed instead of silently proceeding."""
    connector = StripeConnector(api_key="sk_live_not_read_only_000000", company_id="company-x")

    try:
        asyncio.run(_collect(connector))
        raised = False
    except ValueError as exc:
        raised = True
        assert "read-only" in str(exc)

    assert raised
    assert respx_mock.calls == []


def test_fetch_rows_with_no_api_key_raises_without_calling_stripe(respx_mock):
    connector = StripeConnector(api_key=None, company_id="company-x")

    try:
        asyncio.run(_collect(connector))
        raised = False
    except ValueError:
        raised = True

    assert raised
    assert respx_mock.calls == []


def test_test_connection_true_when_stripe_is_reachable(respx_mock):
    respx_mock.get(
        "https://api.stripe.com/v1/subscriptions",
        headers={"Authorization": "Bearer rk_test_readonly_123456"},
    ).mock(return_value=httpx.Response(200, json={"object": "list", "data": [], "has_more": False}))

    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = StripeConnector(api_key=None, company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_for_a_non_readonly_key():
    connector = StripeConnector(api_key="sk_live_not_read_only_000000", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_unauthorized(respx_mock):
    respx_mock.get("https://api.stripe.com/v1/subscriptions").mock(
        return_value=httpx.Response(401, json={"error": {"message": "invalid key"}})
    )
    connector = StripeConnector(api_key="rk_bad_key", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_a_rerun_does_not_create_duplicate_stored_rows(respx_mock):
    """AC: 'A rerun does not create duplicates.'"""
    _mock_stripe_api(respx_mock)
    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    asyncio.run(_collect(connector))
    asyncio.run(_collect(connector))  # rerun with the exact same upstream data

    stored = {key: value for key, value in crm_records_store.items() if key[0] == "company-x"}
    # 2 subscriptions + 2 charges, exactly once each despite two runs.
    assert len(stored) == 4


def test_rerun_updates_existing_row_in_place_rather_than_appending(respx_mock):
    """A rerun with changed upstream data updates the stored row instead of
    creating a second, stale copy next to it."""
    _mock_stripe_api(respx_mock)
    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    asyncio.run(_collect(connector))

    respx_mock.get(
        "https://api.stripe.com/v1/subscriptions",
        headers={"Authorization": "Bearer rk_test_readonly_123456"},
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "sub_1", "object": "subscription", "status": "canceled", "customer": "cus_1"},
                    {"id": "sub_2", "object": "subscription", "status": "active", "customer": "cus_2"},
                ],
                "has_more": False,
            },
        )
    )

    asyncio.run(_collect(connector))

    stored = {key: value for key, value in crm_records_store.items() if key[0] == "company-x"}
    assert len(stored) == 4  # still no duplicates
    updated = stored[("company-x", "stripe", "subscription", "sub_1")]
    assert updated["status"] == "canceled"  # updated in place


def test_stored_rows_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's synced Stripe rows must never be readable through
    Company B's id.
    """
    _mock_stripe_api(respx_mock)
    connector_a = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-a")
    connector_b = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-b")

    asyncio.run(_collect(connector_a))

    rows_for_a = [key for key in crm_records_store if key[0] == "company-a"]
    rows_for_b = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_a) == 4
    assert rows_for_b == []

    # Company B syncing never sees or inherits Company A's rows.
    asyncio.run(_collect(connector_b))
    rows_for_b_after = [key for key in crm_records_store if key[0] == "company-b"]
    assert len(rows_for_b_after) == 4
    assert len(rows_for_a) == 4  # untouched by company B's sync


def test_sync_endpoint_uses_the_companys_own_saved_stripe_key(respx_mock):
    """Integration: POST /companies/{id}/connections/stripe/sync reads the
    company's own saved credential, reaches Stripe, and reads
    subscriptions and revenue through the shared connector contract.
    """
    company_id = _create_company()
    _save_stripe_key(company_id, api_key="rk_test_company_key")
    _mock_stripe_api(respx_mock, api_key="rk_test_company_key")

    resp = client.post(f"/companies/{company_id}/connections/stripe/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "stripe"
    assert body["rows_read"] == 4
    assert body["error"] is None

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 4


def test_sync_endpoint_reruns_without_duplicating_rows(respx_mock):
    company_id = _create_company()
    _save_stripe_key(company_id, api_key="rk_test_company_key")
    _mock_stripe_api(respx_mock, api_key="rk_test_company_key")

    client.post(f"/companies/{company_id}/connections/stripe/sync")
    second = client.post(f"/companies/{company_id}/connections/stripe/sync")

    assert second.status_code == 200
    assert second.json()["rows_read"] == 4

    stored = [key for key in crm_records_store if key[0] == company_id]
    assert len(stored) == 4


def test_sync_endpoint_uses_a_different_companys_key_for_that_company_only(respx_mock):
    """Row-level security at the HTTP layer: two companies, two different
    saved keys, and company A's sync must never use company B's key."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    _save_stripe_key(company_a, api_key="rk_test_key_a")
    _save_stripe_key(company_b, api_key="rk_test_key_b")
    _mock_stripe_api(respx_mock, api_key="rk_test_key_a")
    _mock_stripe_api(respx_mock, api_key="rk_test_key_b")

    resp_a = client.post(f"/companies/{company_a}/connections/stripe/sync")
    assert resp_a.json()["error"] is None

    rows_a = [key for key in crm_records_store if key[0] == company_a]
    rows_b = [key for key in crm_records_store if key[0] == company_b]
    assert len(rows_a) == 4
    assert rows_b == []


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/stripe/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None


def test_sync_endpoint_with_a_non_readonly_key_reports_an_error_not_a_crash():
    """DoD: Read-only connectors. A saved sk_... key must never be used to
    call Stripe through the sync endpoint either."""
    company_id = _create_company()
    _save_stripe_key(company_id, api_key="sk_live_not_read_only_000000")

    resp = client.post(f"/companies/{company_id}/connections/stripe/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None
    assert "read-only" in body["error"]


def test_sync_unknown_company_still_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/stripe/sync")
    assert resp.status_code == 404


def test_write_access_signal_read_only_for_a_restricted_key():
    """SD-10: Stripe's Restricted-key prefix is the real write-access
    signal this connector reports through write_access_signal()."""
    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")
    assert connector.write_access_signal() == "read_only"


def test_write_access_signal_write_for_a_secret_key():
    connector = StripeConnector(api_key="sk_live_not_read_only_000000", company_id="company-x")
    assert connector.write_access_signal() == "write"


def test_write_access_signal_unknown_with_no_key_configured():
    connector = StripeConnector(api_key=None, company_id="company-x")
    assert connector.write_access_signal() == "unknown"
