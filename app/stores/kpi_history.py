"""In-process KPI-history store, keyed by (company_id, kpi).

SD-22 scope only: give each company's weekly KPI readings their own
bucket, so one company's trend history can never be read back through
another company's id — same deliberate in-memory scope as
app/stores/companies.py (SD-02) and app/stores/sync_runs.py (SD-11),
ahead of SD-04's real dedicated-Postgres RLS table.

This is the "real multi-week history table" the SD-22 issue's "Code to
reuse" note calls for porting smb-dash's trend-fetching and comparison
date math against. SD-19 ("A scorecard with six headline KPIs") is the
story that will eventually populate this store from live synced data for
all six headline KPIs — it was still open/not built on this repo at the
time SD-22 landed (confirmed via `gh issue view`), so SD-22 ships this
narrow history store itself rather than blocking on it. SD-19's job is to
decide *which* KPIs get readings and *how* each is calculated from synced
connector data; this store only needs a place to put a (company, kpi,
week) -> value reading once some other story computes one, and a way to
read them back as a sorted series. Swapping this dict for a real table is
SD-04's job, not SD-22's.

Each entry only ever gets appended to (never overwritten by week), same
append-only rule as sync_runs_store and weekly_report_imports_store — a
later week's reading must never erase an earlier week's.
"""
from datetime import date
from typing import Dict, List, Tuple

from pydantic import BaseModel

KpiHistoryKey = Tuple[str, str]  # (company_id, kpi)


class KpiReading(BaseModel):
    """One week's reading for one KPI."""

    week_of: date
    value: float


kpi_history_store: Dict[KpiHistoryKey, List[KpiReading]] = {}


def record_reading(company_id: str, kpi: str, week_of: date, value: float) -> None:
    """Append one week's reading. Never overwrites an existing week's
    reading for this (company, kpi) — only ever appends.
    """
    key = (company_id, kpi)
    kpi_history_store.setdefault(key, []).append(
        KpiReading(week_of=week_of, value=value)
    )


def readings_for_kpi(company_id: str, kpi: str) -> List[KpiReading]:
    """Every stored reading for one company's one KPI, sorted oldest to
    newest. Scoped strictly by company_id — never reachable via another
    company's id. Returns an empty list for a KPI with no readings yet
    (not an error — absence of history is a valid, empty state).
    """
    readings = list(kpi_history_store.get((company_id, kpi), []))
    readings.sort(key=lambda r: r.week_of)
    return readings


def kpi_names_for_company(company_id: str) -> List[str]:
    """Every distinct KPI name this company has at least one recorded
    reading for, sorted for a stable response order. Scoped strictly by
    company_id — never includes a KPI name only ever recorded under a
    different company's id.

    There is no fixed "headline KPI" registry anywhere in this repo (see
    this module's own docstring and app/stores/reports.py's) — "every
    KPI" for a company (SD-23) is discovered from this store itself,
    whatever names a caller has already recorded readings under, never a
    hardcoded list.
    """
    return sorted(
        kpi for (cid, kpi) in kpi_history_store.keys() if cid == company_id
    )
