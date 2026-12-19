"""SD-20: As a CEO, I want every number to show its source and when it
was pulled, so that I can trust it.

Acceptance criteria under test:
- Each KPI value in GET /companies/{id}/kpis shows a source, a
  pulled-at timestamp, and exactly one status label: verified, watch,
  corrected or missing.

Endpoint: GET /companies/{id}/kpis (unchanged route — SD-19's existing
response shape only gains two new fields: `pulled_at` and
`source_status`. SD-19's own `source` field is unchanged and still
required; `status` (SD-24's goal-based on_track/behind/unknown) is
untouched by this story — source_status is a new, separate field so
neither story's contract breaks the other's.

See app.metrics.kpi_freshness for the full state-machine rationale
(missing > corrected > watch > verified precedence, and why). This file
only tests that the router wires the real stores
(app/stores/sync_runs.py, app/stores/weekly_report_imports.py) into
that engine correctly, end to end over HTTP.

Row-level security test (DoD): one company's sync runs and imports must
never be readable, nor affect source_status, through another company's
id.
"""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import SyncRun
from app.main import app
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record
from app.stores.kpi_history import kpi_history_store
from app.stores.kpis import kpi_goals_store
from app.stores.sync_runs import record_run, sync_runs_store
from app.stores.weekly_report_imports import (
    WeeklyReportImport,
    record_import,
    weekly_report_imports_store,
)

client = TestClient(app)

VERIFIED_USER = {
    "status": "READY",
    "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    crm_records_store.clear()
    kpi_history_store.clear()
    kpi_goals_store.clear()
    sync_runs_store.clear()
    weekly_report_imports_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()
    kpi_history_store.clear()
    kpi_goals_store.clear()
    sync_runs_store.clear()
    weekly_report_imports_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _active_subscription(external_id="sub_1", amount=10_000, interval="month"):
    return {
        "record_type": "subscription",
        "external_id": external_id,
        "status": "active",
        "customer": f"cus_{external_id}",
        "created": "2026-01-01T00:00:00+00:00",
        "canceled_at": None,
        "amount": amount,
        "currency": "usd",
        "interval": interval,
    }


def _record_sync(company_id, tool, ago: timedelta):
    ended_at = datetime.now(timezone.utc) - ago
    record_run(
        company_id,
        SyncRun(tool=tool, started_at=ended_at - timedelta(minutes=5), ended_at=ended_at, rows_read=5, error=None),
    )


def test_every_kpi_has_pulled_at_and_source_status_fields():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis")

    assert resp.status_code == 200
    for kpi in resp.json()["kpis"]:
        assert "pulled_at" in kpi
        assert "source_status" in kpi


def test_source_status_is_only_ever_one_of_the_four_allowed_labels():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())
    _record_sync(company["id"], "stripe", ago=timedelta(hours=1))

    resp = client.get(f"/companies/{company['id']}/kpis")

    allowed = {"verified", "watch", "corrected", "missing"}
    for kpi in resp.json()["kpis"]:
        assert kpi["source_status"] in allowed


def test_a_kpi_with_no_synced_source_data_is_missing_with_no_pulled_at():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis")

    for kpi in resp.json()["kpis"]:
        assert kpi["source_status"] == "missing"
        assert kpi["pulled_at"] is None


def test_a_kpi_with_a_fresh_connector_sync_is_verified():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())
    _record_sync(company["id"], "stripe", ago=timedelta(hours=1))

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["source_status"] == "verified"
    assert mrr["pulled_at"] is not None


def test_a_kpi_with_a_value_but_no_recorded_sync_is_watch():
    """A value can exist (computed from already-synced rows) with no
    sync run ever recorded for that tool — e.g. rows inserted directly.
    Nothing says when this was last pulled, so it must read as watch,
    never verified."""
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["source_status"] == "watch"
    assert mrr["pulled_at"] is None


def test_a_kpi_with_a_stale_connector_sync_is_watch():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())
    _record_sync(company["id"], "stripe", ago=timedelta(days=30))

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["source_status"] == "watch"
    assert mrr["pulled_at"] is not None


def test_a_kpi_with_a_newer_manual_import_is_corrected():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())
    _record_sync(company["id"], "stripe", ago=timedelta(days=10))
    record_import(
        company["id"],
        WeeklyReportImport(id="imp-1", report_date=datetime.now(timezone.utc).date(), numbers={"mrr": 500.0}),
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["source_status"] == "corrected"
    assert mrr["pulled_at"] is not None


def test_pulled_at_is_scoped_strictly_by_company_id_row_level_security():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    upsert_record(company_a["id"], "stripe", "subscription", "sub_1", _active_subscription())
    upsert_record(company_b["id"], "stripe", "subscription", "sub_1", _active_subscription())
    _record_sync(company_a["id"], "stripe", ago=timedelta(hours=1))
    # company_b has no sync recorded at all.

    resp_a = client.get(f"/companies/{company_a['id']}/kpis")
    resp_b = client.get(f"/companies/{company_b['id']}/kpis")

    mrr_a = next(k for k in resp_a.json()["kpis"] if k["kpi"] == "mrr")
    mrr_b = next(k for k in resp_b.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr_a["source_status"] == "verified"
    assert mrr_b["source_status"] == "watch"
    assert mrr_b["pulled_at"] is None


def test_a_manual_import_for_company_a_never_affects_company_b():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    upsert_record(company_a["id"], "stripe", "subscription", "sub_1", _active_subscription())
    upsert_record(company_b["id"], "stripe", "subscription", "sub_1", _active_subscription())
    _record_sync(company_a["id"], "stripe", ago=timedelta(days=10))
    _record_sync(company_b["id"], "stripe", ago=timedelta(days=10))
    record_import(
        company_a["id"],
        WeeklyReportImport(id="imp-1", report_date=datetime.now(timezone.utc).date(), numbers={"mrr": 500.0}),
    )

    resp_a = client.get(f"/companies/{company_a['id']}/kpis")
    resp_b = client.get(f"/companies/{company_b['id']}/kpis")

    mrr_a = next(k for k in resp_a.json()["kpis"] if k["kpi"] == "mrr")
    mrr_b = next(k for k in resp_b.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr_a["source_status"] == "corrected"
    assert mrr_b["source_status"] == "watch"


def test_an_import_naming_a_different_kpi_does_not_correct_this_one():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())
    _record_sync(company["id"], "stripe", ago=timedelta(hours=1))
    record_import(
        company["id"],
        WeeklyReportImport(id="imp-1", report_date=datetime.now(timezone.utc).date(), numbers={"new_leads": 5.0}),
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["source_status"] == "verified"


def test_existing_source_field_is_unchanged_by_this_story():
    """SD-20 adds new fields; it must never remove or rename SD-19's
    existing `source` field."""
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["source"] == "stripe"
