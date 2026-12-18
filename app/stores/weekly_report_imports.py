"""In-process weekly-report-import store, keyed by company_id.

SD-17 scope only: give each company's pasted weekly reports their own
bucket, so one company's imported numbers can never be read back through
another company's id — same deliberate in-memory scope as
app/stores/companies.py (SD-02) and app/stores/sync_runs.py (SD-11),
ahead of a real dedicated-Postgres RLS table (SD-04). Swapping this dict
for the real table is a later story's job, not SD-17's.

Each entry only ever gets appended to (never overwritten), same rule as
sync_runs_store: pasting a new week's report must never erase an earlier
week's imported numbers.
"""
from datetime import date
from typing import Dict, List

from pydantic import BaseModel, Field


class WeeklyReportImport(BaseModel):
    """One pasted weekly report, saved with its date.

    `source` is fixed to "imported" (AC: "numbers show on the scorecard
    labeled as imported") — the tag SD-19's scorecard will read once it
    exists, distinguishing these numbers from ones a connector synced.
    """

    id: str
    report_date: date
    numbers: Dict[str, float]
    source: str = "imported"


weekly_report_imports_store: Dict[str, List[WeeklyReportImport]] = {}


def record_import(company_id: str, report: WeeklyReportImport) -> None:
    weekly_report_imports_store.setdefault(company_id, []).append(report)


def list_imports(company_id: str) -> List[WeeklyReportImport]:
    return list(weekly_report_imports_store.get(company_id, []))
