"""SD-18: As a developer, I want a scheduled daily sync for every
connected tool, so that data stays fresh without anyone pasting it.

Acceptance criteria under test:
- Syncs run for every company, for every registered tool.
- A tool that is not connected is skipped (never synced, never recorded
  as a run).
- Each sync that does run is recorded through the existing SD-11
  sync-run store, scoped by company_id (row-level isolation) exactly as
  POST /connections/{tool}/sync already does.

This module is the job body itself (DoD: "background job — no new
endpoint"). What actually triggers it once a day (cron, a container
scheduler, etc.) is a deployment/ops concern outside this app's code and
is intentionally out of scope here — see the PR description for why.
"""
import asyncio
import uuid

from app.connectors.base import BaseConnector
from app.connectors.registry import CONNECTOR_REGISTRY
from app.jobs.daily_sync import run_daily_sync_for_all_companies
from app.stores.companies import companies_store
from app.stores.sync_runs import latest_run, sync_runs_store


class _DailySyncConnectedToolConnector(BaseConnector):
    """A tool with valid credentials: reachable, should be synced."""

    tool = "daily-sync-connected-tool"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        yield {"id": "a"}
        yield {"id": "b"}


class _DailySyncNotConnectedToolConnector(BaseConnector):
    """A tool with no credentials configured: must be skipped entirely."""

    tool = "daily-sync-not-connected-tool"

    async def test_connection(self) -> bool:
        return False

    async def fetch_rows(self):
        raise AssertionError(
            "fetch_rows() must never run for a tool that isn't connected"
        )
        if False:  # pragma: no cover - keeps this an async generator
            yield {}


def _create_company(name: str) -> str:
    company_id = str(uuid.uuid4())
    companies_store[company_id] = {
        "id": company_id,
        "name": name,
        "owner_user_id": "11111111-1111-1111-1111-111111111111",
        "owner_email": "owner@example.com",
    }
    return company_id


def setup_function():
    companies_store.clear()
    sync_runs_store.clear()
    CONNECTOR_REGISTRY["daily-sync-connected-tool"] = _DailySyncConnectedToolConnector
    CONNECTOR_REGISTRY["daily-sync-not-connected-tool"] = (
        _DailySyncNotConnectedToolConnector
    )


def teardown_function():
    companies_store.clear()
    sync_runs_store.clear()
    CONNECTOR_REGISTRY.pop("daily-sync-connected-tool", None)
    CONNECTOR_REGISTRY.pop("daily-sync-not-connected-tool", None)


def test_connected_tool_is_synced_and_recorded_for_each_company():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    asyncio.run(run_daily_sync_for_all_companies())

    run_a = latest_run(company_a, "daily-sync-connected-tool")
    run_b = latest_run(company_b, "daily-sync-connected-tool")
    assert run_a is not None
    assert run_b is not None
    assert run_a.rows_read == 2
    assert run_b.rows_read == 2


def test_not_connected_tool_is_skipped_never_synced_never_recorded():
    company_id = _create_company("Company A")

    asyncio.run(run_daily_sync_for_all_companies())

    # fetch_rows() raising above would already fail the run; this also
    # confirms no run was recorded at all for the unreachable tool.
    assert latest_run(company_id, "daily-sync-not-connected-tool") is None


def test_sync_runs_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    One company's daily sync run must never show up under another
    company's id.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    asyncio.run(run_daily_sync_for_all_companies())

    run_a = latest_run(company_a, "daily-sync-connected-tool")
    run_b = latest_run(company_b, "daily-sync-connected-tool")
    assert run_a is not None and run_b is not None
    # Each company's recorded run is reachable only through its own id.
    assert sync_runs_store[(company_a, "daily-sync-connected-tool")] == [run_a]
    assert sync_runs_store[(company_b, "daily-sync-connected-tool")] == [run_b]
    assert (company_a, "daily-sync-connected-tool") != (
        company_b,
        "daily-sync-connected-tool",
    )


def test_no_companies_is_a_no_op():
    # Nothing registered as a company: the job must not error.
    asyncio.run(run_daily_sync_for_all_companies())
    assert sync_runs_store == {}
