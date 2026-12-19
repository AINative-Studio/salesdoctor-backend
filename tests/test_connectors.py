"""SD-11: As a developer, I want one shared connector contract, so that each
new tool is a small job.

Acceptance criteria under test:
- A connector provides a test, a sync and a status.
- A sync records its start, end, rows read and any error.
- Adding a stub connector needs no change outside the connector's own code.
"""
import asyncio

import pytest

from app.connectors.base import BaseConnector, ConnectorStatus, SyncRun
from app.connectors.registry import CONNECTOR_REGISTRY, register_connector


class _StubOkConnector(BaseConnector):
    """A minimal, well-behaved stub connector used only by these tests."""

    tool = "stub-ok"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        yield {"id": "1"}
        yield {"id": "2"}


class _StubFailingConnector(BaseConnector):
    """A stub connector whose fetch blows up partway through."""

    tool = "stub-failing"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        yield {"id": "1"}
        raise RuntimeError("upstream exploded")


class _StubUnreachableConnector(BaseConnector):
    """A stub connector that can never connect."""

    tool = "stub-unreachable"

    async def test_connection(self) -> bool:
        return False

    async def fetch_rows(self):
        if False:
            yield {}


def test_connector_provides_test_sync_and_status():
    """A connector provides a test, a sync and a status (AC 1)."""
    connector = _StubOkConnector()
    assert hasattr(connector, "test_connection")
    assert hasattr(connector, "sync")
    assert hasattr(connector, "status")
    assert callable(connector.test_connection)
    assert callable(connector.sync)
    assert callable(connector.status)


def test_connector_status_before_any_sync_is_never_synced():
    connector = _StubOkConnector()
    status = connector.status()
    assert isinstance(status, ConnectorStatus)
    assert status.tool == "stub-ok"
    assert status.last_sync is None


def test_test_connection_returns_true_when_reachable():
    connector = _StubOkConnector()
    ok = asyncio.run(connector.test_connection())
    assert ok is True


def test_test_connection_returns_false_when_unreachable():
    connector = _StubUnreachableConnector()
    ok = asyncio.run(connector.test_connection())
    assert ok is False


def test_sync_records_start_end_rows_read_and_no_error_on_success():
    connector = _StubOkConnector()
    run = asyncio.run(connector.sync())

    assert isinstance(run, SyncRun)
    assert run.started_at is not None
    assert run.ended_at is not None
    assert run.ended_at >= run.started_at
    assert run.rows_read == 2
    assert run.error is None


def test_sync_records_rows_read_so_far_and_the_error_on_failure():
    connector = _StubFailingConnector()
    run = asyncio.run(connector.sync())

    assert run.started_at is not None
    assert run.ended_at is not None
    assert run.rows_read == 1
    assert run.error is not None
    assert "upstream exploded" in run.error


def test_status_reflects_the_most_recent_sync_run():
    connector = _StubOkConnector()
    run = asyncio.run(connector.sync())

    status = connector.status()
    assert status.last_sync is not None
    assert status.last_sync.rows_read == run.rows_read
    assert status.last_sync.started_at == run.started_at


def test_adding_a_stub_connector_needs_no_change_outside_its_own_code():
    """AC 3: registering a connector is purely additive — the registry
    picks it up via a decorator, with no base/router edits required.
    """

    @register_connector
    class _BrandNewStub(BaseConnector):
        tool = "stub-brand-new"

        async def test_connection(self) -> bool:
            return True

        async def fetch_rows(self):
            yield {"id": "only-row"}

    assert "stub-brand-new" in CONNECTOR_REGISTRY
    assert CONNECTOR_REGISTRY["stub-brand-new"] is _BrandNewStub

    del CONNECTOR_REGISTRY["stub-brand-new"]


def test_registering_a_connector_with_no_tool_name_is_rejected():
    """register_connector guards against a connector that forgets to set
    a non-empty `tool` name -- registering it under "" would silently
    make it unreachable by every tool-name lookup in this contract
    (the router's _require_connector, every sync/test/status route) while
    still occupying a registry slot, so this is refused outright with a
    clear error rather than registered broken.
    """
    with pytest.raises(ValueError, match="must set a non-empty `tool` name"):

        @register_connector
        class _NoToolNameStub(BaseConnector):
            tool = ""

            async def test_connection(self) -> bool:
                return True

            async def fetch_rows(self):
                if False:
                    yield {}

    assert "" not in CONNECTOR_REGISTRY
