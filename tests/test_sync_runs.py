"""SD-12: GET /companies/{id}/sync-runs

Story: As an admin, I want a log of every sync run, so that I can see what
ran and what failed.

Acceptance criteria under test:
- Each run shows time, tool, row counts and errors.
- A failed run does not erase the last good data.

Plus the definition-of-done's row-level security test: one company's sync
log must never be visible through another company's id.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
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
class _LogOkConnector(BaseConnector):
    """Registered only for this test module's own use: always succeeds."""

    tool = "log-ok-tool"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        yield {"id": "a"}
        yield {"id": "b"}


@register_connector
class _LogFailingConnector(BaseConnector):
    """Registered only for this test module's own use: fails partway."""

    tool = "log-failing-tool"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        yield {"id": "1"}
        raise RuntimeError("upstream exploded")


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


def test_sync_runs_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/sync-runs")
    assert resp.status_code == 404


def test_sync_runs_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/sync-runs")
    assert resp.status_code == 401


def test_sync_runs_empty_when_nothing_has_synced_yet():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/sync-runs")
    assert resp.status_code == 200
    assert resp.json() == []


def test_sync_runs_shows_time_tool_row_counts_and_errors():
    """AC: Each run shows time, tool, row counts and errors."""
    company_id = _create_company()
    client.post(f"/companies/{company_id}/connections/log-ok-tool/sync")
    client.post(f"/companies/{company_id}/connections/log-failing-tool/sync")

    resp = client.get(f"/companies/{company_id}/sync-runs")
    assert resp.status_code == 200
    runs = resp.json()
    assert len(runs) == 2

    by_tool = {run["tool"]: run for run in runs}

    ok_run = by_tool["log-ok-tool"]
    assert ok_run["started_at"] is not None
    assert ok_run["ended_at"] is not None
    assert ok_run["rows_read"] == 2
    assert ok_run["error"] is None

    failed_run = by_tool["log-failing-tool"]
    assert failed_run["started_at"] is not None
    assert failed_run["ended_at"] is not None
    assert failed_run["rows_read"] == 1
    assert "upstream exploded" in failed_run["error"]


def test_a_failed_run_does_not_erase_the_last_good_data():
    """AC: A failed run does not erase the last good data.

    A tool that previously synced OK, then fails on a later run, must
    still show its earlier good run in the log — not just the failure.
    """
    company_id = _create_company()

    # First sync succeeds...
    first = client.post(f"/companies/{company_id}/connections/log-ok-tool/sync")
    assert first.json()["rows_read"] == 2
    assert first.json()["error"] is None

    # ...swap in a failing fetch for the same tool and sync again.
    @register_connector
    class _LogOkConnector(BaseConnector):  # noqa: F811 - deliberate re-registration
        tool = "log-ok-tool"

        async def test_connection(self) -> bool:
            return True

        async def fetch_rows(self):
            yield {"id": "a"}
            raise RuntimeError("second run blew up")

    second = client.post(f"/companies/{company_id}/connections/log-ok-tool/sync")
    assert second.json()["error"] is not None

    resp = client.get(f"/companies/{company_id}/sync-runs")
    runs = [run for run in resp.json() if run["tool"] == "log-ok-tool"]
    assert len(runs) == 2

    runs.sort(key=lambda run: run["started_at"])
    assert runs[0]["rows_read"] == 2
    assert runs[0]["error"] is None
    assert runs[1]["error"] is not None


def test_sync_runs_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's sync-run log must never appear under Company B's id.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.post(f"/companies/{company_a}/connections/log-ok-tool/sync")

    resp_a = client.get(f"/companies/{company_a}/sync-runs")
    assert len(resp_a.json()) == 1

    resp_b = client.get(f"/companies/{company_b}/sync-runs")
    assert resp_b.status_code == 200
    assert resp_b.json() == []
