"""SD-18: As a developer, I want a scheduled daily sync for every
connected tool, so that data stays fresh without anyone pasting it.

This module is the job body only (DoD: "background job — no new
endpoint"). It runs every registered connector (app/connectors/registry.py)
for every known company, skipping any tool that is not connected, and
records each run through the existing SD-11 sync-run store
(app/stores/sync_runs.py) — the same contract and store
POST /companies/{id}/connections/{tool}/sync already uses, so a daily run
and a manual one look identical in the sync-run log (SD-12).

Scope note (see the PR description for the full rationale): this story's
"Code to reuse" citation named core's Celery infra
(core/src/backend/app/celery_tasks/) as reusable for "the scheduling
mechanism itself." That file exists, but this repo has no Celery, no
broker, and no task-queue config of any kind today — pulling one in would
be new infrastructure, not reuse, and is out of scope for a 2-point story.
What's implemented here is the job body: a plain async function any
scheduler (cron, a container's CronJob, Celery beat once it exists) can
invoke once a day. `__main__` below is the thin entrypoint a cron-style
trigger calls; wiring the actual daily trigger is a deployment/ops
decision, not application code.
"""
from __future__ import annotations

import asyncio

from app.connectors.registry import CONNECTOR_REGISTRY
from app.stores.companies import companies_store
from app.stores.sync_runs import record_run


async def run_daily_sync_for_all_companies() -> None:
    """Run every registered connector's sync() for every company.

    AC: "A tool that is not connected is skipped" — test_connection() is
    checked before fetch_rows() ever runs, so an unreachable tool is
    never synced and never recorded, rather than recorded as a failed
    run.

    Each company's runs are recorded strictly under that company's own
    id (record_run(company_id, run)), the same row-level isolation the
    manual sync endpoint already relies on.
    """
    company_ids = list(companies_store.keys())

    for company_id in company_ids:
        for connector_cls in CONNECTOR_REGISTRY.values():
            connector = connector_cls()
            if not await connector.test_connection():
                continue
            run = await connector.sync()
            record_run(company_id, run)


if __name__ == "__main__":  # pragma: no cover - thin cron/CronJob entrypoint
    asyncio.run(run_daily_sync_for_all_companies())
