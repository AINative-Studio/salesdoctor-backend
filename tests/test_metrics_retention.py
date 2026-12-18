"""SD-27: As a CEO, I want GRR, NRR and CAC on the scorecard, so that I
see retention and acquisition cost.

Acceptance criteria under test:
- All three are calculated in code from synced data.
- Each shows source and label.
- A missing input shows as missing.

Endpoints:
- GET /companies/{id}/metrics/retention
- GET /companies/{id}/metrics/cac

Row-level security test (DoD): one company's subscriptions must never be
readable, nor counted, through another company's id.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record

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
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def _subscription(amount, interval="month", created="2026-01-01T00:00:00+00:00", status="active", canceled_at=None):
    return {
        "record_type": "subscription",
        "status": status,
        "customer": "cus_1",
        "amount": amount,
        "currency": "usd",
        "interval": interval,
        "created": created,
        "canceled_at": canceled_at,
    }


def test_get_retention_returns_grr_and_nrr_with_source_and_label():
    """AC: 'All three are calculated in code from synced data.' /
    'Each shows source and label.'"""
    company_id = _create_company()
    upsert_record(company_id, "stripe", "subscription", "sub_1", _subscription(10_000))

    resp = client.get(
        f"/companies/{company_id}/metrics/retention",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["grr"] == 1.0
    assert body["nrr"] == 1.0
    assert body["source"] == "stripe"
    assert body["label"] == "Gross and Net Revenue Retention"


def test_get_retention_with_no_synced_subscriptions_reports_missing():
    """AC: 'A missing input shows as missing.'"""
    company_id = _create_company()

    resp = client.get(
        f"/companies/{company_id}/metrics/retention",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["grr"] is None
    assert body["nrr"] is None
    assert body["missing_reason"] is not None


def test_get_retention_unknown_company_returns_404():
    resp = client.get(
        f"/companies/{uuid.uuid4()}/metrics/retention",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )
    assert resp.status_code == 404


def test_get_retention_defaults_to_the_trailing_calendar_month_with_no_params():
    company_id = _create_company()
    upsert_record(company_id, "stripe", "subscription", "sub_1", _subscription(10_000, created="2020-01-01T00:00:00+00:00"))

    resp = client.get(f"/companies/{company_id}/metrics/retention")

    assert resp.status_code == 200
    body = resp.json()
    assert body["grr"] == 1.0


def test_get_retention_is_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    upsert_record(company_a, "stripe", "subscription", "sub_1", _subscription(10_000))
    # Company B has no subscriptions at all.

    resp_a = client.get(
        f"/companies/{company_a}/metrics/retention",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )
    resp_b = client.get(
        f"/companies/{company_b}/metrics/retention",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )

    assert resp_a.json()["grr"] == 1.0
    assert resp_b.json()["grr"] is None  # company B never sees company A's MRR


def test_get_cac_reports_missing_with_new_customer_count():
    """AC: 'A missing input shows as missing.' CAC cannot be computed
    without a synced S&M spend figure, but the new-customer count is
    still real and reported."""
    company_id = _create_company()
    upsert_record(company_id, "stripe", "subscription", "sub_1", _subscription(10_000, created="2026-02-10T00:00:00+00:00"))

    resp = client.get(
        f"/companies/{company_id}/metrics/cac",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["value"] is None
    assert body["new_customers"] == 1
    assert body["source"] == "stripe"
    assert body["label"] == "Customer Acquisition Cost"
    assert body["missing_reason"] is not None
    assert "spend" in body["missing_reason"].lower()


def test_get_cac_unknown_company_returns_404():
    resp = client.get(
        f"/companies/{uuid.uuid4()}/metrics/cac",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )
    assert resp.status_code == 404


def test_get_cac_is_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    upsert_record(company_a, "stripe", "subscription", "sub_1", _subscription(10_000, created="2026-02-10T00:00:00+00:00"))

    resp_a = client.get(
        f"/companies/{company_a}/metrics/cac",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )
    resp_b = client.get(
        f"/companies/{company_b}/metrics/cac",
        params={"period_start": "2026-02-01", "period_end": "2026-03-01"},
    )

    assert resp_a.json()["new_customers"] == 1
    assert resp_b.json()["new_customers"] == 0
