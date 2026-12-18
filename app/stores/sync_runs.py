"""In-process sync-run store, keyed by (company_id, tool).

SD-11 scope only: give each company's connector runs their own bucket, so
one company's sync history can never be read back through another
company's id — same deliberate in-memory scope as
app/stores/companies.py (SD-02), ahead of SD-04's real dedicated-Postgres
RLS table. Swapping this dict for the real table is SD-04/SD-12's job,
not SD-11's.
"""
from typing import Dict, List, Tuple

from app.connectors.base import SyncRun

sync_runs_store: Dict[Tuple[str, str], List[SyncRun]] = {}


def record_run(company_id: str, run: SyncRun) -> None:
    key = (company_id, run.tool)
    sync_runs_store.setdefault(key, []).append(run)


def latest_run(company_id: str, tool: str) -> SyncRun | None:
    runs = sync_runs_store.get((company_id, tool))
    if not runs:
        return None
    return runs[-1]


def all_runs(company_id: str) -> List[SyncRun]:
    """All sync runs recorded for a company, across every tool, oldest first.

    SD-12 scope: a log of every sync run for a company. Reads straight off
    the SD-11 store that already appends (never overwrites) each run, so a
    failed run never erases the last good data for that tool — it is just
    the next entry in the list, alongside the earlier successful one.
    """
    runs: List[SyncRun] = []
    for (c_id, _tool), tool_runs in sync_runs_store.items():
        if c_id == company_id:
            runs.extend(tool_runs)
    runs.sort(key=lambda run: run.started_at)
    return runs
