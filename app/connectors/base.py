"""SD-11: As a developer, I want one shared connector contract, so that
each new tool is a small job.

A connector talks to exactly one external tool (HubSpot, Stripe, a call
recorder, ...). Every connector implements three things:

- test_connection(): can we reach the tool with the credentials we have?
- sync(): pull rows, recording start, end, rows read and any error.
- status(): what happened last time we synced?

`core-wt-8946/src/backend/app/connectors/base.py` was checked as a
candidate reuse source (per the SD-11 issue's "Code to reuse" note) and is
a ZeroMemory-ingestion-shaped `BaseConnector` (fetch -> embed -> remember
into ZeroMemory) with no test()/status() split and no sync-run recording
at all — it does not fit this contract and nothing from it is reused here.
This module is a new, purpose-built contract for read-only external-tool
sync with sync-run tracking, per the gap analysis (docs/gap-analysis.md,
SD-11 row): "Build new ... not directly reusable."

A concrete connector only needs to subclass BaseConnector, set `tool`,
and implement `test_connection()` + `fetch_rows()` — everything else
(timing, row counting, error capture, status reporting) is handled here
so adding a new tool never requires touching this file or the router.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import AsyncGenerator, Optional

from pydantic import BaseModel


class SyncRun(BaseModel):
    """A record of one sync attempt: start, end, rows read and any error."""

    tool: str
    started_at: datetime
    ended_at: datetime
    rows_read: int
    error: Optional[str] = None


class ConnectorStatus(BaseModel):
    """What a connector's last sync attempt looked like, if any."""

    tool: str
    last_sync: Optional[SyncRun] = None


class BaseConnector(ABC):
    """Shared contract every tool connector implements.

    Read-only by design (DoD: "Read-only connectors") — fetch_rows() only
    reads from the external tool; no connector in this contract writes
    back to it. Also by design (DoD: "No AI arithmetic") this base class
    does no scoring, classification, or numeric transformation of rows —
    it only counts them and records plain sync metadata.
    """

    #: Short tool name — must be unique across the connector registry.
    tool: str = ""

    def __init__(self) -> None:
        self._last_run: Optional[SyncRun] = None

    @abstractmethod
    async def test_connection(self) -> bool:
        """Return True if this connector can currently reach the tool."""

    @abstractmethod
    def fetch_rows(self) -> AsyncGenerator[dict, None]:
        """Yield rows read from the external tool. Read-only: must not
        write/create/update/delete anything in the external tool.
        """

    def write_access_signal(self) -> str:
        """Whether the configured credential itself has write access to
        the external tool, if that can be determined at all.

        Returns one of "read_only", "write" or "unknown". The default is
        "unknown" — most tools (HubSpot, Salesforce, Attio, ...) expose no
        structural way to tell a read-only token from a read/write one
        without an extra scope-introspection call per tool, which does not
        generalize as one shared mechanism (SD-10's sizing note; true
        per-tool write-access detection is SD-11 follow-up work). A
        connector overrides this only when it has a real signal today —
        e.g. StripeConnector's Restricted-key (`rk_...`) requirement.
        Never guess here: "unknown" is the honest answer when no real
        signal exists, not a fabricated "read_only".
        """
        return "unknown"

    async def sync(self) -> SyncRun:
        """Run one sync attempt, recording start, end, rows read and any
        error encountered partway through. Never raises — a failure is
        captured on the returned SyncRun instead, so a caller can record
        and report it rather than crash.
        """
        started_at = datetime.now(timezone.utc)
        rows_read = 0
        error: Optional[str] = None

        try:
            async for _row in self.fetch_rows():
                rows_read += 1
        except Exception as exc:  # noqa: BLE001 - captured on the run, not swallowed
            error = f"{type(exc).__name__}: {exc}"

        ended_at = datetime.now(timezone.utc)
        run = SyncRun(
            tool=self.tool,
            started_at=started_at,
            ended_at=ended_at,
            rows_read=rows_read,
            error=error,
        )
        self._last_run = run
        return run

    def status(self) -> ConnectorStatus:
        """Report this connector's most recent sync run, if any."""
        return ConnectorStatus(tool=self.tool, last_sync=self._last_run)
