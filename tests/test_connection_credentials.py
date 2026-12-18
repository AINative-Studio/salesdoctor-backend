"""SD-08: PUT/DELETE /companies/{id}/connections/{tool}

As an owner, I want to paste an API key or access token for a tool, so
that Sales Doctor can read it.

Acceptance criteria covered here:
- The key is saved through the credential vault, encrypted.
- The key is never logged and never shown again after saving.
- A key can be removed or replaced.

Definition of done also covered here:
- Starts with a failing test (this file)
- Row-level security test passes (company isolation)
"""
import logging
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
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


def test_put_connection_saves_key_and_never_returns_raw_value():
    company_id = _create_company()

    resp = client.put(
        f"/companies/{company_id}/connections/hubspot",
        json={"api_key": "sk-super-secret-value-123"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert "sk-super-secret-value-123" not in str(body)
    assert body["tool"] == "hubspot"
    assert body["connected"] is True
    # Only a masked representation is ever echoed back.
    assert "masked_key" in body
    assert body["masked_key"] != "sk-super-secret-value-123"


def test_put_connection_encrypts_key_at_rest():
    company_id = _create_company()

    client.put(
        f"/companies/{company_id}/connections/hubspot",
        json={"api_key": "sk-super-secret-value-123"},
    )

    stored = connection_credentials_store[(company_id, "hubspot")]
    # The raw secret must never appear anywhere in the stored record.
    assert "sk-super-secret-value-123" not in str(stored)
    assert stored["encrypted_value"] != "sk-super-secret-value-123"


def test_put_connection_key_is_never_logged(caplog):
    company_id = _create_company()

    with caplog.at_level(logging.DEBUG):
        client.put(
            f"/companies/{company_id}/connections/hubspot",
            json={"api_key": "sk-super-secret-value-123"},
        )

    for record in caplog.records:
        assert "sk-super-secret-value-123" not in record.getMessage()


def test_put_connection_unknown_company_returns_404():
    resp = client.put(
        f"/companies/{uuid.uuid4()}/connections/hubspot",
        json={"api_key": "sk-anything"},
    )
    assert resp.status_code == 404


def test_put_connection_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.put(
        f"/companies/{company_id}/connections/hubspot",
        json={"api_key": "sk-anything"},
    )
    assert resp.status_code == 401


def test_put_connection_replaces_existing_key():
    company_id = _create_company()

    client.put(
        f"/companies/{company_id}/connections/hubspot",
        json={"api_key": "sk-first-value"},
    )
    first_encrypted = connection_credentials_store[(company_id, "hubspot")]["encrypted_value"]

    resp = client.put(
        f"/companies/{company_id}/connections/hubspot",
        json={"api_key": "sk-second-value"},
    )

    assert resp.status_code == 200
    second_encrypted = connection_credentials_store[(company_id, "hubspot")]["encrypted_value"]
    assert second_encrypted != first_encrypted


def test_delete_connection_removes_key():
    company_id = _create_company()
    client.put(
        f"/companies/{company_id}/connections/hubspot",
        json={"api_key": "sk-first-value"},
    )

    resp = client.delete(f"/companies/{company_id}/connections/hubspot")

    assert resp.status_code == 200
    assert (company_id, "hubspot") not in connection_credentials_store


def test_delete_connection_unknown_connection_returns_404():
    company_id = _create_company()
    resp = client.delete(f"/companies/{company_id}/connections/hubspot")
    assert resp.status_code == 404


def test_delete_connection_requires_authentication():
    company_id = _create_company()
    client.put(
        f"/companies/{company_id}/connections/hubspot",
        json={"api_key": "sk-first-value"},
    )
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.delete(f"/companies/{company_id}/connections/hubspot")
    assert resp.status_code == 401


def test_connection_credentials_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's stored key must never be reachable, visible, or deletable
    through Company B's id, even for the same tool.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.put(
        f"/companies/{company_a}/connections/hubspot",
        json={"api_key": "sk-company-a-secret"},
    )

    # Company B never connected hubspot, so it has no stored credential...
    assert (company_b, "hubspot") not in connection_credentials_store
    # ...and cannot delete Company A's credential through its own id.
    resp = client.delete(f"/companies/{company_b}/connections/hubspot")
    assert resp.status_code == 404
    # Company A's credential is untouched.
    assert (company_a, "hubspot") in connection_credentials_store
