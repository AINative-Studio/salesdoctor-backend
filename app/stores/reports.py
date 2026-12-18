"""In-process monthly-report store, keyed by company_id.

SD-72 scope only: build a report from this company's own already-saved
KPI history (app/stores/kpi_history.py, SD-22), never from a fabricated
or AI-computed number — same deliberate in-memory scope as
app/stores/report_template.py (SD-71) and app/stores/companies.py
(SD-02), ahead of SD-04's real dedicated-Postgres RLS table. Swapping
this dict for the real table is SD-04's job, not SD-72's.

"Code to reuse" on the SD-72 issue names core's
src/backend/app/api/v1/ledger/reporting.py (`create_report`/`get_report`)
as "structurally close" — read directly before writing this module. Its
create/list/get shape (a Draft report row, created from request data,
looked up later by company + report id) is adapted below via
`create_report`/`list_reports`/`get_report`. Its own figure data comes
from a separate Ledger-side KPI service this repo doesn't have, so the
actual number-pulling logic here reads this repo's own
`kpi_history_store` instead — there is no shared figure-bundle model to
literally import across repos.

No "figure-bundle model" (the issue's phrase) existed anywhere in this
repo before this change (confirmed: no hits for that phrase, and
`kpi_history.py`'s `KpiReading` carries only `week_of`/`value`, no
source or pull-time) — `ReportFigure` below is the first thing in this
repo to carry source/pulled_at/label per number, extending the pattern
`KpiReading` started rather than replacing it.

Each number on a report is looked up by KPI name against this company's
`kpi_history_store` (SD-22) — the only real, already-synced/entered
multi-week number store this repo has today. There is no fixed
"headline KPI" registry anywhere in this codebase (confirmed: no
STANDARD_STAGES-style constant for KPI names — `kpi_history_store` is
keyed by whatever string name a caller already used), so the caller
names which KPIs belong on a report at creation time; this store never
invents a KPI list on its own.

A KPI with no stored reading yet produces a figure with `value=None`,
`source=None`, and `pulled_at=None` — AC: "A missing source shows as
missing" (and code-quality.md: "a value that couldn't be computed shows
as missing, never silently as zero"). This read path never calls an AI
model (DoD: "No AI arithmetic") — the only KPI math involved
(`readings_for_kpi`'s sort) is unchanged plain Python from SD-22.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.stores.kpi_history import readings_for_kpi


class ReportFigure(BaseModel):
    """One number on a report, always carrying where it came from.

    AC: "Every number shows source, pull time and label." A figure for a
    KPI with no saved reading yet has `value`/`source`/`pulled_at` all
    `None` rather than a fabricated 0 — the missing-source case the AC
    calls out by name.
    """

    label: str
    kpi: str
    value: Optional[float] = None
    source: Optional[str] = None
    pulled_at: Optional[datetime] = None


class Report(BaseModel):
    id: str
    company_id: str
    period: str
    created_at: datetime
    figures: List[ReportFigure] = Field(default_factory=list)


#: Keyed by company_id, each entry append-only (never overwritten by a
#: later report for the same period) — same rule as kpi_history_store
#: and sync_runs_store: a new report must never erase an earlier one.
reports_store: Dict[str, List[Report]] = {}


def _build_figure(company_id: str, kpi: str, label: str) -> ReportFigure:
    """Latest saved reading for one KPI, or a missing figure.

    Reads the *latest* stored reading (readings_for_kpi returns them
    oldest-to-newest) — the most recent number this company has actually
    saved for that KPI, never an average or an invented interpolation.
    """
    readings = readings_for_kpi(company_id, kpi)
    if not readings:
        return ReportFigure(label=label, kpi=kpi, value=None, source=None, pulled_at=None)

    latest = readings[-1]
    return ReportFigure(
        label=label,
        kpi=kpi,
        value=latest.value,
        source="kpi_history",
        pulled_at=datetime.now(timezone.utc),
    )


def create_report(company_id: str, period: str, kpis: Dict[str, str]) -> Report:
    """Build and save a new report from this company's own saved numbers.

    `kpis` maps each KPI name to the label it should show on the report
    (e.g. {"mrr": "Monthly Recurring Revenue"}) — the caller names which
    numbers belong on this report; this store never guesses a KPI list.
    Scoped strictly by company_id: the figures it builds only ever read
    *this* company's kpi_history_store entries.
    """
    figures = [_build_figure(company_id, kpi, label) for kpi, label in kpis.items()]
    report = Report(
        id=str(uuid.uuid4()),
        company_id=company_id,
        period=period,
        created_at=datetime.now(timezone.utc),
        figures=figures,
    )
    reports_store.setdefault(company_id, []).append(report)
    return report


def list_reports(company_id: str) -> List[Report]:
    """Every saved report for this company, oldest first. Scoped strictly
    by company_id — never reachable via another company's id."""
    return list(reports_store.get(company_id, []))


def get_report(company_id: str, report_id: str) -> Optional[Report]:
    """One saved report, or None if it doesn't exist *for this company*.

    Looked up only within this company's own bucket of reports—a report
    id that belongs to a different company is indistinguishable from an
    unknown id (row-level isolation, same pattern as
    app/stores/report_template.py).
    """
    for report in reports_store.get(company_id, []):
        if report.id == report_id:
            return report
    return None
