"""SD-72: As a founder, I want to build a monthly report from live data,
so that I don't rebuild it by hand.

Acceptance criteria under test:
- The report fills from saved numbers.
- Every number shows source, pull time and label.
- A missing source shows as missing.

Plus the definition-of-done's row-level security test: one company's
saved reports must never be visible, nor creatable, through another
company's id.

Endpoints:
- POST /companies/{id}/reports
- GET  /companies/{id}/reports
- GET  /companies/{id}/reports/{report_id}
"""
import uuid
from datetime import date

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.kpi_history import kpi_history_store, record_reading
from app.stores.reports import reports_store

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
    kpi_history_store.clear()
    reports_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    kpi_history_store.clear()
    reports_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


# --- POST /companies/{id}/reports ----------------------------------------


def test_post_report_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.post(f"/companies/{company_id}/reports", json={"period": "2026-12", "kpis": {}})
    assert resp.status_code == 401


def test_post_report_unknown_company_returns_404():
    resp = client.post(
        f"/companies/{uuid.uuid4()}/reports", json={"period": "2026-12", "kpis": {}}
    )
    assert resp.status_code == 404


def test_post_report_fills_figure_from_saved_kpi_history():
    """AC: 'The report fills from saved numbers.'"""
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 11, 30), 10_000.0)
    record_reading(company_id, "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.post(
        f"/companies/{company_id}/reports",
        json={
            "period": "2026-12",
            "kpis": {"mrr": "Monthly Recurring Revenue"},
        },
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["company_id"] == company_id
    assert body["period"] == "2026-12"
    assert len(body["figures"]) == 1

    figure = body["figures"][0]
    # The latest saved reading, not an average or earlier value.
    assert figure["value"] == 12_000.0
    assert figure["kpi"] == "mrr"


def test_post_report_figure_shows_source_pull_time_and_label():
    """AC: 'Every number shows source, pull time and label.'"""
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "Monthly Recurring Revenue"}},
    )

    figure = resp.json()["figures"][0]
    assert figure["label"] == "Monthly Recurring Revenue"
    assert figure["source"] == "kpi_history"
    assert figure["pulled_at"] is not None


def test_post_report_missing_source_shows_as_missing_not_zero():
    """AC: 'A missing source shows as missing.'

    A KPI with no saved reading yet must not produce a fabricated 0 —
    value/source/pulled_at must all come back missing (code-quality.md:
    'a value that couldn't be computed shows as missing, never silently
    as zero').
    """
    company_id = _create_company()

    resp = client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": {"churn": "Churn Rate"}},
    )

    assert resp.status_code == 201
    figure = resp.json()["figures"][0]
    assert figure["label"] == "Churn Rate"
    assert figure["kpi"] == "churn"
    assert figure["value"] is None
    assert figure["source"] is None
    assert figure["pulled_at"] is None


def test_post_report_handles_mix_of_present_and_missing_kpis():
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.post(
        f"/companies/{company_id}/reports",
        json={
            "period": "2026-12",
            "kpis": {"mrr": "MRR", "churn": "Churn Rate"},
        },
    )

    figures_by_kpi = {f["kpi"]: f for f in resp.json()["figures"]}
    assert figures_by_kpi["mrr"]["value"] == 12_000.0
    assert figures_by_kpi["mrr"]["source"] == "kpi_history"
    assert figures_by_kpi["churn"]["value"] is None
    assert figures_by_kpi["churn"]["source"] is None


# --- GET /companies/{id}/reports ------------------------------------------


def test_get_reports_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/reports")
    assert resp.status_code == 401


def test_get_reports_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/reports")
    assert resp.status_code == 404


def test_get_reports_returns_empty_list_for_a_new_company():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/reports")
    assert resp.status_code == 200
    assert resp.json()["reports"] == []


def test_get_reports_lists_previously_created_reports():
    company_id = _create_company()
    client.post(f"/companies/{company_id}/reports", json={"period": "2026-11", "kpis": {}})
    client.post(f"/companies/{company_id}/reports", json={"period": "2026-12", "kpis": {}})

    resp = client.get(f"/companies/{company_id}/reports")
    periods = [r["period"] for r in resp.json()["reports"]]
    assert periods == ["2026-11", "2026-12"]


# --- GET /companies/{id}/reports/{report_id} -------------------------------


def test_get_report_detail_requires_authentication():
    company_id = _create_company()
    report_id = client.post(
        f"/companies/{company_id}/reports", json={"period": "2026-12", "kpis": {}}
    ).json()["id"]
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company_id}/reports/{report_id}")
    assert resp.status_code == 401


def test_get_report_detail_unknown_report_returns_404():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/reports/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_get_report_detail_returns_the_saved_report():
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 14), 12_000.0)
    created = client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "MRR"}},
    ).json()

    resp = client.get(f"/companies/{company_id}/reports/{created['id']}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == created["id"]
    assert body["figures"][0]["value"] == 12_000.0


# --- DoD: row-level security test ------------------------------------------


def test_reports_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's saved reports must never be visible, nor reachable, through
    Company B's id — even when both share the same process-wide store.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    record_reading(company_a, "mrr", date(2026, 12, 14), 99_000.0)

    report_a = client.post(
        f"/companies/{company_a}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "MRR"}},
    ).json()

    # Company B's own report list never includes company A's report.
    reports_b = client.get(f"/companies/{company_b}/reports").json()["reports"]
    assert reports_b == []

    # Company A's report id is unreachable through company B's id.
    resp_wrong_company = client.get(f"/companies/{company_b}/reports/{report_a['id']}")
    assert resp_wrong_company.status_code == 404

    # A company B report built from the same kpi name never sees company
    # A's saved reading.
    report_b = client.post(
        f"/companies/{company_b}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "MRR"}},
    ).json()
    assert report_b["figures"][0]["value"] is None
