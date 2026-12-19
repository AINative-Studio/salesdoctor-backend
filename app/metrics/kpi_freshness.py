"""SD-20: As a CEO, I want every number to show its source and when it
was pulled, so that I can trust it.

Endpoint: GET /companies/{id}/kpis

Acceptance criteria:
- Each KPI value shows a source, a pulled-at timestamp, and exactly one
  status label: verified, watch, corrected or missing.

This module is the calculation engine only — it knows nothing about
HTTP or storage, same split-engine-from-storage shape as
app/metrics/headline_kpis.py and app/metrics/account_health.py. The
router (app/routers/kpis.py) reads a company's latest connector sync
run (app/stores/sync_runs.py, SD-11) and pasted weekly-report imports
(app/stores/weekly_report_imports.py, SD-17) and hands them to
`classify_freshness` below, alongside the already-computed
HeadlineKpiValue (SD-19).

No "verified/watch/corrected/missing" concept existed anywhere in this
repo before this change — confirmed via `gh issue view 22` and a repo
grep (the only prior hits are app/metrics/account_health.py's unrelated
"Account Health watch list" and this story's own forward references
from app/routers/kpis.py and app/stores/investor_update.py). This is a
new, purpose-built taxonomy, not an adaptation of an existing one.
smb-dash/src/lib/kpi/metricDictionary.ts (the issue's "code to reuse"
note) does not exist in this checkout to read from at all.

The four states, in order of precedence (most authoritative first):

1. missing — SD-19's own value is None (no source data synced for this
   KPI at all). Nothing to source or date; always wins regardless of
   any import or sync run, since there is no real number to attach
   either to.
2. corrected — a human has pasted a newer number for this exact KPI
   (SD-17's weekly-report import, app/stores/weekly_report_imports.py)
   than the connector's own last recorded sync for this KPI's source
   tool. SD-17's own docstring already named this the shape SD-19's
   scorecard would read "numbers labeled as imported" from — it was
   never actually wired into the scorecard until this story. A manual
   correction outranks even a fresh sync: it is the most recent truth
   this company has on record, and code-quality.md's "history is
   append-only" rule means an older sync's numbers must never silently
   keep top billing over a human's newer, explicit override.
3. watch — the KPI has a real value, but either no connector sync has
   ever been recorded for its source tool (app/stores/sync_runs.py), or
   the last one is older than STALE_AFTER. A number this old cannot be
   called verified — it needs a human's attention.
4. verified — the KPI has a real value, backed by a connector sync for
   its source tool recorded within STALE_AFTER, with no newer manual
   correction on top of it.

STALE_AFTER reuses the exact 7-day threshold app.stores.investor_update
already established (its own STALE_AFTER, SD-79) for "how long ago can
a pulled number be before it's stale" — the same real precedent this
repo already set, not a new number invented for this story.

`pulled_at` is the moment the shown value actually came from: the
sync's `ended_at` when verified/watch (watch may have no sync at all,
so pulled_at is None in that case — there is nothing to honestly date),
the import's `report_date` (as a UTC midnight timestamp — a pasted
report carries only a date, never a time) when corrected, and None when
missing.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from pydantic import BaseModel

from app.connectors.base import SyncRun
from app.metrics.headline_kpis import HeadlineKpiValue
from app.stores.weekly_report_imports import WeeklyReportImport

#: Same 7-day staleness bar app.stores.investor_update.STALE_AFTER
#: already established for "how long ago a pulled number can be before
#: it's stale" — reused here rather than inventing a second threshold
#: for the same real-world question.
STALE_AFTER = timedelta(days=7)

#: The only four valid source_status values (AC: "exactly one status
#: label: verified, watch, corrected or missing").
MISSING = "missing"
CORRECTED = "corrected"
WATCH = "watch"
VERIFIED = "verified"


class KpiFreshness(BaseModel):
    """One KPI's source_status and pulled_at — the two fields SD-20 adds
    on top of SD-19's existing value/source/label shape."""

    source_status: str
    pulled_at: Optional[datetime] = None


def _report_pulled_at(report_date) -> datetime:
    """A pasted weekly report (app.stores.weekly_report_imports) carries
    only a date, never a time — midnight UTC on that date is the most
    honest timestamp available, never a fabricated time-of-day."""
    return datetime.combine(report_date, datetime.min.time(), tzinfo=timezone.utc)


def _latest_import_for_kpi(kpi: str, imports: List[WeeklyReportImport]) -> Optional[WeeklyReportImport]:
    """The most recently dated pasted report that actually names this
    KPI, or None if no import ever mentioned it. A report with no entry
    for this KPI is never treated as a correction for it (code-
    quality.md: never fabricate a relationship that isn't really
    there)."""
    relevant = [report for report in imports if kpi in report.numbers]
    if not relevant:
        return None
    return max(relevant, key=lambda report: report.report_date)


def classify_freshness(
    kpi: HeadlineKpiValue,
    *,
    latest_sync: Optional[SyncRun],
    imports: List[WeeklyReportImport],
    now: Optional[datetime] = None,
) -> KpiFreshness:
    """Classify one already-computed KPI into exactly one of
    missing/corrected/watch/verified, and say when the shown value was
    actually pulled. Pure function — the router owns reading
    sync_runs_store and weekly_report_imports_store.
    """
    now = now or datetime.now(timezone.utc)

    if kpi.value is None:
        return KpiFreshness(source_status=MISSING, pulled_at=None)

    newest_import = _latest_import_for_kpi(kpi.kpi, imports)
    if newest_import is not None:
        import_pulled_at = _report_pulled_at(newest_import.report_date)
        # Compare by calendar date, not exact clock time: a pasted report
        # only ever carries a date (never a time-of-day), so a report
        # dated the same day as a sync is still the newer, more
        # authoritative human input — it must not lose to the sync
        # merely for lacking a timestamp finer than a day.
        if latest_sync is None or newest_import.report_date >= latest_sync.ended_at.date():
            return KpiFreshness(source_status=CORRECTED, pulled_at=import_pulled_at)

    if latest_sync is None:
        return KpiFreshness(source_status=WATCH, pulled_at=None)

    if now - latest_sync.ended_at > STALE_AFTER:
        return KpiFreshness(source_status=WATCH, pulled_at=latest_sync.ended_at)

    return KpiFreshness(source_status=VERIFIED, pulled_at=latest_sync.ended_at)
