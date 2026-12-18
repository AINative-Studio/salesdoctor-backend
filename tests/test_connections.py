"""SD-11: POST /companies/{id}/connections/{tool}/sync

Covers the endpoint itself plus the definition-of-done's row-level
security test: one company's sync runs must never be visible/triggerable
through another company's id.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.registry import CONNECTOR_REGISTRY, register_connector
from app.connectors.base import BaseConnector
from app.main import app
from app.stores.companies import companies_store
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


@register_connector
class _TestToolConnector(BaseConnector):
    """Registered only for this test module's own use."""

    tool = "test-tool"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        yield {"id": "a"}
        yield {"id": "b"}
        yield {"id": "c"}


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    sync_runs_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    sync_runs_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def test_sync_unknown_tool_returns_404():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/not-a-real-tool/sync")
    assert resp.status_code == 404


def test_sync_unknown_company_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/connections/test-tool/sync")
    assert resp.status_code == 404


def test_sync_runs_the_connector_and_returns_rows_read():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/test-tool/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "test-tool"
    assert body["rows_read"] == 3
    assert body["error"] is None
    assert body["started_at"] is not None
    assert body["ended_at"] is not None


def test_sync_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.post(f"/companies/{company_id}/connections/test-tool/sync")
    assert resp.status_code == 401


def test_sync_runs_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's sync runs must never appear under Company B's id, even
    for the same tool.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.post(f"/companies/{company_a}/connections/test-tool/sync")

    # Company A has a recorded run for this tool...
    assert sync_runs_store[(company_a, "test-tool")] != []

    # ...but Company B, which never synced, has none — and cannot reach
    # Company A's recorded run through its own id.
    assert sync_runs_store.get((company_b, "test-tool"), []) == []

    resp = client.get(f"/companies/{company_b}/connections/test-tool/status")
    assert resp.status_code == 200
    assert resp.json()["last_sync"] is None


def test_status_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/connections/test-tool/status")
    assert resp.status_code == 404
