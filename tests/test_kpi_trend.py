"""SD-22: As a user, I want to click a KPI and see its trend, so that I
understand how it moved.

Acceptance criteria:
- A modal shows multi-week readings for that KPI. (Backend AC: the trend
  endpoint returns every stored multi-week reading for that KPI.)
- The chart uses the adapted smb-dash trend component. (Frontend-only; the
  backend's job is to supply the series + comparison math that component
  reads — see app/routers/kpi_trend.py's module docstring.)

Endpoint: GET /companies/{id}/kpis/{kpi}/trend
"""
from datetime import date

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.kpi_history import kpi_history_store, record_reading

client = TestClient(app)

OWNER = {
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
    return OWNER


def setup_function():
    companies_store.clear()
    kpi_history_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    kpi_history_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_trend_returns_every_multi_week_reading_for_that_kpi():
    """AC: 'A modal shows multi-week readings for that KPI' — the backend
    must return the full stored series, not just the latest point."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 11, 30), 10_000.0)
    record_reading(company["id"], "mrr", date(2026, 12, 7), 11_000.0)
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    assert resp.status_code == 200
    body = resp.json()
    assert body["kpi"] == "mrr"
    readings = body["readings"]
    assert len(readings) == 3
    assert [r["value"] for r in readings] == [10_000.0, 11_000.0, 12_000.0]
    assert readings[0]["week_of"] == "2026-11-30"


def test_trend_readings_are_sorted_oldest_to_newest_regardless_of_insert_order():
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    record_reading(company["id"], "mrr", date(2026, 11, 30), 10_000.0)
    record_reading(company["id"], "mrr", date(2026, 12, 7), 11_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    weeks = [r["week_of"] for r in resp.json()["readings"]]
    assert weeks == ["2026-11-30", "2026-12-07", "2026-12-14"]


def test_trend_includes_comparison_against_the_previous_period():
    """Ported comparison math (smb-dash's getComparisonPeriod +
    calculateDelta): the latest reading is compared against the prior one,
    computed in code — no AI arithmetic (DoD)."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 7), 10_000.0)
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    comparison = resp.json()["comparison"]
    assert comparison["current_value"] == 12_000.0
    assert comparison["previous_value"] == 10_000.0
    assert comparison["absolute_delta"] == 2_000.0
    assert comparison["percent_delta"] == 20.0


def test_trend_comparison_is_null_with_fewer_than_two_readings():
    """A single reading has nothing to compare against — this must show as
    missing, never silently as a zero change (code-quality.md: 'a value
    that couldn't be computed shows as missing, never silently as zero')."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    body = resp.json()
    assert body["readings"] != []
    assert body["comparison"] is None


def test_trend_returns_empty_series_for_a_kpi_with_no_readings_yet():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis/unknown-kpi/trend")

    assert resp.status_code == 200
    body = resp.json()
    assert body["readings"] == []
    assert body["comparison"] is None


def test_trend_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/kpis/mrr/trend")
    assert resp.status_code == 404


def test_trend_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    assert resp.status_code == 401


def test_trend_is_scoped_to_its_own_company_row_level_security():
    """Row-level security: company A's KPI history must never be readable
    through company B's id, even though both share the same process-wide
    store (same pattern as test_members.py's row-level-security test)."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    record_reading(company_a["id"], "mrr", date(2026, 12, 14), 99_000.0)

    resp = client.get(f"/companies/{company_b['id']}/kpis/mrr/trend")

    assert resp.status_code == 200
    assert resp.json()["readings"] == []
