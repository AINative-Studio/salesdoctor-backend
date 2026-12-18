"""SD-10: As an owner, I want to test a connection, so that I know a key
works and is read-only.

Acceptance criteria under test:
- A test reports works, fails or has write access.
- A key with write access is flagged as a warning.

Endpoint: POST /companies/{id}/connections/{tool}/test

Write-access detection is only as real as each connector's own signal.
Today, exactly one registered connector (Stripe) has a structural
read/write signal: its Restricted-key (`rk_...`) requirement. Every other
connector has no such signal yet, so this story reports "unknown" for
them rather than fabricating a guess — see BaseConnector.write_access_
signal()'s default and app/connectors/stripe_connector.py's override.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (the test endpoint never writes anything)
- No AI arithmetic
- Row-level security test passes (company isolation)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.credential_vault import encrypt_value, mask_value
from app.main import app
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store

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


@register_connector
class _AlwaysWorksConnector(BaseConnector):
    """Registered only for this test module's own use: works, no
    write-access signal (default -> unknown)."""

    tool = "test-tool-works"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        yield {"id": "a"}


@register_connector
class _AlwaysFailsConnector(BaseConnector):
    """Registered only for this test module's own use: fails."""

    tool = "test-tool-fails"

    async def test_connection(self) -> bool:
        return False

    async def fetch_rows(self):
        return
        yield  # pragma: no cover - makes this an async generator


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    connection_credentials_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    connection_credentials_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def test_test_endpoint_unknown_tool_returns_404():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/not-a-real-tool/test")
    assert resp.status_code == 404


def test_test_endpoint_unknown_company_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/test-tool-works/test")
    assert resp.status_code == 404


def test_test_endpoint_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.post(f"/companies/{company_id}/connections/test-tool-works/test")
    assert resp.status_code == 401


def test_test_endpoint_reports_works_true_when_connector_is_reachable():
    """AC: 'A test reports works ... '"""
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/test-tool-works/test")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "test-tool-works"
    assert body["works"] is True


def test_test_endpoint_reports_fails_false_when_connector_is_unreachable():
    """AC: '... or fails.'"""
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/test-tool-fails/test")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "test-tool-fails"
    assert body["works"] is False


def test_test_endpoint_reports_unknown_write_access_with_no_connector_signal():
    """A connector with no real write-access signal must report 'unknown'
    — never a fabricated guess of read_only or write."""
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/test-tool-works/test")

    body = resp.json()
    assert body["write_access"] == "unknown"
    assert body["warning"] is False


def test_test_endpoint_never_calls_fetch_rows_read_only():
    """DoD: Read-only connectors. Testing a connection must never sync or
    write rows — it only calls test_connection()/write_access_signal()."""

    calls: list[str] = []

    @register_connector
    class _TrackedConnector(BaseConnector):
        tool = "test-tool-tracked"

        async def test_connection(self) -> bool:
            calls.append("test_connection")
            return True

        async def fetch_rows(self):
            calls.append("fetch_rows")
            return
            yield  # pragma: no cover

    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/test-tool-tracked/test")

    assert resp.status_code == 200
    assert calls == ["test_connection"]


def test_test_endpoint_flags_warning_true_for_a_non_readonly_stripe_key(respx_mock):
    """AC: 'A key with write access is flagged as a warning.' Stripe's
    rk_.../sk_... prefix is the one real write-access signal available
    today (app/connectors/stripe_connector.py)."""
    company_id = _create_company()
    connection_credentials_store[(company_id, "stripe")] = {
        "tool": "stripe",
        "encrypted_value": encrypt_value("sk_live_not_read_only_000000"),
        "masked_value": mask_value("sk_live_not_read_only_000000"),
    }

    resp = client.post(f"/companies/{company_id}/connections/stripe/test")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "stripe"
    assert body["write_access"] == "write"
    assert body["warning"] is True


def test_test_endpoint_reports_read_only_for_a_proper_stripe_restricted_key(respx_mock):
    respx_mock.get("https://api.stripe.com/v1/subscriptions").mock(
        return_value=httpx.Response(200, json={"object": "list", "data": [], "has_more": False})
    )
    company_id = _create_company()
    connection_credentials_store[(company_id, "stripe")] = {
        "tool": "stripe",
        "encrypted_value": encrypt_value("rk_test_readonly_123456"),
        "masked_value": mask_value("rk_test_readonly_123456"),
    }

    resp = client.post(f"/companies/{company_id}/connections/stripe/test")

    assert resp.status_code == 200
    body = resp.json()
    assert body["works"] is True
    assert body["write_access"] == "read_only"
    assert body["warning"] is False


def test_test_endpoint_is_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes. Testing company B's connection
    must never use or reveal company A's saved credential."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    connection_credentials_store[(company_a, "stripe")] = {
        "tool": "stripe",
        "encrypted_value": encrypt_value("rk_company_a_key"),
        "masked_value": mask_value("rk_company_a_key"),
    }
    # Company B has no saved key at all.

    resp = client.post(f"/companies/{company_b}/connections/stripe/test")

    assert resp.status_code == 200
    body = resp.json()
    assert body["works"] is False  # no key configured for company B
