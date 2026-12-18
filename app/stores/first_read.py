"""In-process First Read store, keyed by company_id.

SD-49 scope only: give each company a place to hold its latest First Read
findings, so one company's diagnostic can never be read back through
another company's id — same deliberate in-memory scope as
app/stores/cleaning_rules.py (SD-14), app/stores/moves.py (SD-33) and
app/stores/companies.py (SD-02), ahead of SD-04's real dedicated-Postgres
RLS table. Swapping this dict for the real table is SD-04's job, not
SD-49's.

Only the latest run is kept per company (AC: "the latest First Read
findings") — re-running overwrites the previous result, same as
app/stores/cleaning_rules.py's set_cleaning_rules; there's no append-only
requirement here, unlike sync_runs_store or kpi_history_store, since a
First Read is a point-in-time snapshot, not a history series.
"""
from datetime import datetime, timezone
from typing import Dict, List

from pydantic import BaseModel

from app.diagnostics.first_read import Finding


class FirstReadResult(BaseModel):
    """One company's latest First Read run."""

    company_id: str
    ran_at: datetime
    findings: List[Finding]


first_read_store: Dict[str, FirstReadResult] = {}


def save_first_read(company_id: str, findings: List[Finding]) -> FirstReadResult:
    result = FirstReadResult(
        company_id=company_id,
        ran_at=datetime.now(timezone.utc),
        findings=findings,
    )
    first_read_store[company_id] = result
    return result


def get_first_read(company_id: str) -> FirstReadResult | None:
    """This company's latest First Read result, or None if it has never
    run yet. Never falls back to another company's result."""
    return first_read_store.get(company_id)
