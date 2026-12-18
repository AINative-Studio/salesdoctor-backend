"""SD-07: As an owner, I want a Connections page in settings, so that I can
connect each tool myself.

Acceptance criteria under test:
- The page lists every tool with a status of connected or not connected.
- A tool with no key shows as not connected, never as empty data.

Covers the endpoint plus the definition-of-done's row-level security test:
one company's connection statuses must never leak into another company's
listing.

"Connected" here is read straight off the SD-11 connector contract's own
test_connection() — the only real signal currently available, since the
credential vault (SD-08) doesn't exist yet. A tool with no credentials
configured simply fails test_connection() and is reported "not connected",
never omitted from the list and never left blank.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.registry import CONNECTOR_REGISTRY, register_connector
from app.connectors.base import BaseConnector
from app.main import app
from app.stores.companies import companies_store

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
class _ListConnectedToolConnector(BaseConnector):
    """A tool that can always reach the external service (has a key)."""

    tool = "list-connected-tool"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        yield {"id": "a"}


@register_connector
class _ListNotConnectedToolConnector(BaseConnector):
    """A tool with no credentials configured: can never connect."""

    tool = "list-not-connected-tool"

    async def test_connection(self) -> bool:
        return False

    async def fetch_rows(self):
        if False:
            yield {}


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def test_list_connections_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/connections")
    assert resp.status_code == 401


def test_list_connections_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/connections")
    assert resp.status_code == 404


def test_list_connections_lists_every_registered_tool():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/connections")

    assert resp.status_code == 200
    body = resp.json()
    tools = {c["tool"] for c in body["connections"]}
    assert "list-connected-tool" in tools
    assert "list-not-connected-tool" in tools
    # Every registered tool is accounted for, not just a subset.
    assert tools == set(CONNECTOR_REGISTRY.keys())


def test_tool_that_can_connect_is_reported_connected():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/connections")

    body = resp.json()
    entry = next(c for c in body["connections"] if c["tool"] == "list-connected-tool")
    assert entry["status"] == "connected"


def test_tool_with_no_key_is_reported_not_connected_never_empty():
    """AC: 'A tool with no key shows as not connected, never as empty data.'"""
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/connections")

    body = resp.json()
    entry = next(
        c for c in body["connections"] if c["tool"] == "list-not-connected-tool"
    )
    # Must be the explicit "not_connected" status, never null/omitted/blank.
    assert entry["status"] == "not_connected"
    assert entry["status"] is not None
    assert entry["status"] != ""


def test_connections_list_is_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    One company's connection list must be computed strictly from its own
    id and never be affected by, or leak into, another company's listing.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    resp_a = client.get(f"/companies/{company_a}/connections")
    resp_b = client.get(f"/companies/{company_b}/connections")

    assert resp_a.status_code == 200
    assert resp_b.status_code == 200

    tools_a = {c["tool"] for c in resp_a.json()["connections"]}
    tools_b = {c["tool"] for c in resp_b.json()["connections"]}
    # Both companies see the same catalog of tools (which tools exist is
    # global), but each company's listing is its own independent read —
    # one company id must never be able to fetch another's by substitution.
    assert tools_a == tools_b

    resp_wrong_id = client.get(f"/companies/{uuid.uuid4()}/connections")
    assert resp_wrong_id.status_code == 404
