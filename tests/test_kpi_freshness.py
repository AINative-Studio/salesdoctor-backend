"""SD-20: As a CEO, I want every number to show its source and when it
was pulled, so that I can trust it.

Acceptance criteria under test:
- Each KPI value in GET /companies/{id}/kpis shows a source, a
  pulled-at timestamp, and exactly one status label: verified, watch,
  corrected or missing.

This file tests the pure calculation engine (app.metrics.kpi_freshness),
same split-engine-from-storage shape as app.metrics.headline_kpis and
app.metrics.account_health. No HTTP, no storage — just the four-state
label and pulled_at rules given a KPI value, its latest connector sync
run (if any), and its latest manual weekly-report import (if any).

Why these four states, in this order of precedence (most authoritative
first):

- missing: the KPI has no computed value at all (SD-19's own
  missing-not-zero rule). Nothing to source or date.
- corrected: a human has pasted a newer number for this KPI (SD-17's
  weekly-report import) than the connector's own last sync for this
  KPI's source tool. A manual correction is deliberately never
  silently overridden by old connector math — it is the most recent
  truth this company has on record, so it outranks "verified" even
  when the connector sync itself is fresh.
- watch: the KPI has a real computed value, but either no connector
  sync has ever been recorded for its source tool, or the last one is
  older than STALE_AFTER. A number this old cannot be called
  "verified" — it needs a human's attention, not blind trust.
- verified: the KPI has a real computed value, backed by a connector
  sync for its source tool recorded within STALE_AFTER, and no newer
  manual correction exists.

STALE_AFTER reuses the exact 7-day threshold app.stores.investor_update
already established for "how long ago can a pulled number be before
it's stale" — not a new number invented for this story.
"""
from datetime import date, datetime, timedelta, timezone

from app.connectors.base import SyncRun
from app.metrics.headline_kpis import HeadlineKpiValue
from app.metrics.kpi_freshness import STALE_AFTER, classify_freshness
from app.stores.weekly_report_imports import WeeklyReportImport

NOW = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)


def _kpi(value=100.0, source="stripe", kpi="mrr", missing_reason=None) -> HeadlineKpiValue:
    return HeadlineKpiValue(kpi=kpi, value=value, source=source, label="Monthly Recurring Revenue", missing_reason=missing_reason)


def _sync_run(tool="stripe", ended_ago: timedelta = timedelta(hours=1)) -> SyncRun:
    ended_at = NOW - ended_ago
    return SyncRun(tool=tool, started_at=ended_at - timedelta(minutes=5), ended_at=ended_at, rows_read=10, error=None)


def _import(report_date: date, numbers: dict) -> WeeklyReportImport:
    return WeeklyReportImport(id="imp-1", report_date=report_date, numbers=numbers)


def test_a_kpi_with_no_value_is_missing_with_no_pulled_at():
    result = classify_freshness(_kpi(value=None, missing_reason="No Stripe data"), latest_sync=None, imports=[], now=NOW)

    assert result.source_status == "missing"
    assert result.pulled_at is None


def test_a_kpi_with_a_value_but_no_sync_run_at_all_is_watch():
    """No connector sync has ever been recorded for this KPI's source
    tool — the value exists (e.g. seeded or computed some other way) but
    nothing says when it was last pulled, so it cannot be verified."""
    result = classify_freshness(_kpi(), latest_sync=None, imports=[], now=NOW)

    assert result.source_status == "watch"
    assert result.pulled_at is None


def test_a_kpi_backed_by_a_recent_sync_is_verified():
    sync = _sync_run(ended_ago=timedelta(hours=2))

    result = classify_freshness(_kpi(), latest_sync=sync, imports=[], now=NOW)

    assert result.source_status == "verified"
    assert result.pulled_at == sync.ended_at


def test_a_kpi_backed_by_a_sync_older_than_stale_after_is_watch():
    sync = _sync_run(ended_ago=STALE_AFTER + timedelta(hours=1))

    result = classify_freshness(_kpi(), latest_sync=sync, imports=[], now=NOW)

    assert result.source_status == "watch"
    assert result.pulled_at == sync.ended_at


def test_a_kpi_backed_by_a_sync_exactly_at_the_stale_boundary_is_still_verified():
    """The boundary itself counts as fresh (>, not >=) — same convention
    app.stores.investor_update._is_stale already uses."""
    sync = _sync_run(ended_ago=STALE_AFTER)

    result = classify_freshness(_kpi(), latest_sync=sync, imports=[], now=NOW)

    assert result.source_status == "verified"


def test_a_manual_import_newer_than_the_last_sync_is_corrected():
    sync = _sync_run(ended_ago=timedelta(days=10))
    newer_import = _import(report_date=(NOW - timedelta(days=1)).date(), numbers={"mrr": 999.0})

    result = classify_freshness(_kpi(kpi="mrr"), latest_sync=sync, imports=[newer_import], now=NOW)

    assert result.source_status == "corrected"
    assert result.pulled_at == datetime.combine(newer_import.report_date, datetime.min.time(), tzinfo=timezone.utc)


def test_a_manual_import_outranks_even_a_fresh_sync():
    """A human correction is the most recent truth on record and is
    never silently overridden by connector math, even when that sync is
    itself fresh enough to be verified on its own."""
    sync = _sync_run(ended_ago=timedelta(hours=1))
    newer_import = _import(report_date=NOW.date(), numbers={"mrr": 999.0})

    result = classify_freshness(_kpi(kpi="mrr"), latest_sync=sync, imports=[newer_import], now=NOW)

    assert result.source_status == "corrected"


def test_an_import_older_than_the_last_sync_is_ignored():
    sync = _sync_run(ended_ago=timedelta(hours=1))
    older_import = _import(report_date=(NOW - timedelta(days=30)).date(), numbers={"mrr": 999.0})

    result = classify_freshness(_kpi(kpi="mrr"), latest_sync=sync, imports=[older_import], now=NOW)

    assert result.source_status == "verified"
    assert result.pulled_at == sync.ended_at


def test_an_import_for_a_different_kpi_is_ignored():
    """A pasted report only corrects the KPI names it actually contains
    — a report with no entry for this KPI must never be treated as a
    correction for it."""
    sync = _sync_run(ended_ago=timedelta(hours=1))
    unrelated_import = _import(report_date=NOW.date(), numbers={"new_leads": 5.0})

    result = classify_freshness(_kpi(kpi="mrr"), latest_sync=sync, imports=[unrelated_import], now=NOW)

    assert result.source_status == "verified"


def test_the_most_recent_of_several_imports_is_used():
    sync = _sync_run(ended_ago=timedelta(days=10))
    older = _import(report_date=(NOW - timedelta(days=5)).date(), numbers={"mrr": 1.0})
    newer = _import(report_date=(NOW - timedelta(days=1)).date(), numbers={"mrr": 2.0})

    result = classify_freshness(_kpi(kpi="mrr"), latest_sync=sync, imports=[older, newer], now=NOW)

    assert result.source_status == "corrected"
    assert result.pulled_at == datetime.combine(newer.report_date, datetime.min.time(), tzinfo=timezone.utc)


def test_a_missing_kpi_is_never_corrected_even_with_a_newer_import():
    """SD-19's missing-not-zero rule outranks everything else: a KPI
    with no computed value has nothing to correct, so it must always
    report missing, never corrected."""
    newer_import = _import(report_date=NOW.date(), numbers={"mrr": 999.0})

    result = classify_freshness(
        _kpi(value=None, missing_reason="No Stripe data", kpi="mrr"),
        latest_sync=None,
        imports=[newer_import],
        now=NOW,
    )

    assert result.source_status == "missing"
    assert result.pulled_at is None
