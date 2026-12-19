"""SD-19: As a CEO, I want a scorecard with six headline KPIs, so that I
see how the company is doing.

Acceptance criteria under test:
- GET /companies/{id}/kpis returns six headline KPIs, each with value,
  goal, change and status.
- A missing data source shows as missing, never silently as zero.

Endpoint: GET /companies/{id}/kpis

The six headline KPIs are computed from this repo's two landed connectors
(HubSpot — SD-13, Stripe — SD-15) via app/stores/crm_records.py, plus
app.metrics.retention.calculate_retention (SD-27, already merged) for
GRR rather than re-deriving MRR-retention math this story already has:

- mrr: Monthly Recurring Revenue from active Stripe subscriptions.
- new_revenue: Stripe charge revenue, all-time (no created timestamp is
  synced on a charge row yet to window it by).
- active_customers: count of active Stripe subscriptions.
- open_pipeline_value: sum of open (non-won/lost) HubSpot deal amounts.
- new_leads: count of HubSpot leads synced so far.
- grr: Gross Revenue Retention, reusing app.metrics.retention as-is.

SD-19 itself never sets a goal — there is no "set a goal" endpoint yet
(that's SD-24) — so `goal` is None and `status` is "unknown" on every
KPI unless a goal has been written directly into
app/stores/kpis.py's kpi_goals_store (this story's extensibility hook
for SD-24's future writer; exercised directly in this file's status
tests below). `change` is similarly None on a KPI's first-ever reading;
once app/stores/kpi_history.py (SD-22) holds a prior reading for that
KPI, `change` is a real diff against it — never a fabricated 0 in
either case, per code-quality.md's "never silently as zero" rule.

Row-level security test (DoD): one company's KPIs must never be
readable, nor counted, through another company's id.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record
from app.stores.kpi_history import kpi_history_store
from app.stores.kpis import kpi_goals_store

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
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()
    kpi_history_store.clear()
    kpi_goals_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _active_subscription(external_id="sub_1", amount=10_000, interval="month", created="2026-01-01T00:00:00+00:00"):
    return {
        "record_type": "subscription",
        "external_id": external_id,
        "status": "active",
        "customer": f"cus_{external_id}",
        "created": created,
        "canceled_at": None,
        "amount": amount,
        "currency": "usd",
        "interval": interval,
    }


def test_scorecard_returns_exactly_six_headline_kpis():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis")

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["kpis"]) == 6
    kpi_keys = {kpi["kpi"] for kpi in body["kpis"]}
    assert kpi_keys == {
        "mrr",
        "new_revenue",
        "active_customers",
        "open_pipeline_value",
        "new_leads",
        "grr",
    }


def test_every_kpi_has_value_goal_change_and_status_fields():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis")

    assert resp.status_code == 200
    for kpi in resp.json()["kpis"]:
        assert "value" in kpi
        assert "goal" in kpi
        assert "change" in kpi
        assert "status" in kpi


def test_a_kpi_with_no_synced_source_data_is_missing_not_zero():
    """AC: 'A missing data source shows as missing, never silently as
    zero.' A brand-new company has no HubSpot or Stripe rows synced at
    all — every KPI must report value=None with a missing_reason, never
    a fabricated 0."""
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis")

    assert resp.status_code == 200
    for kpi in resp.json()["kpis"]:
        assert kpi["value"] is None
        assert kpi["missing_reason"] is not None
        assert kpi["missing_reason"] != ""


def test_mrr_is_computed_from_active_stripe_subscriptions():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription("sub_1", amount=10_000))
    upsert_record(company["id"], "stripe", "subscription", "sub_2", _active_subscription("sub_2", amount=5_000))

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["value"] == 150.0
    assert mrr["missing_reason"] is None


def test_mrr_excludes_canceled_subscriptions():
    company = _create_company()
    active = _active_subscription("sub_1", amount=10_000)
    canceled = _active_subscription("sub_2", amount=10_000)
    canceled["status"] = "canceled"
    canceled["canceled_at"] = "2026-06-01T00:00:00+00:00"
    upsert_record(company["id"], "stripe", "subscription", "sub_1", active)
    upsert_record(company["id"], "stripe", "subscription", "sub_2", canceled)

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["value"] == 100.0


def test_active_customers_counts_only_active_stripe_subscriptions():
    company = _create_company()
    active = _active_subscription("sub_1")
    canceled = _active_subscription("sub_2")
    canceled["status"] = "canceled"
    upsert_record(company["id"], "stripe", "subscription", "sub_1", active)
    upsert_record(company["id"], "stripe", "subscription", "sub_2", canceled)

    resp = client.get(f"/companies/{company['id']}/kpis")

    active_customers = next(k for k in resp.json()["kpis"] if k["kpi"] == "active_customers")
    assert active_customers["value"] == 1
    assert active_customers["missing_reason"] is None


def test_new_revenue_sums_paid_stripe_charges():
    company = _create_company()
    upsert_record(
        company["id"], "stripe", "revenue", "ch_1",
        {"record_type": "revenue", "external_id": "ch_1", "amount": 2_000, "currency": "usd", "paid": True},
    )
    upsert_record(
        company["id"], "stripe", "revenue", "ch_2",
        {"record_type": "revenue", "external_id": "ch_2", "amount": 3_000, "currency": "usd", "paid": True},
    )
    # Unpaid charges never count as revenue.
    upsert_record(
        company["id"], "stripe", "revenue", "ch_3",
        {"record_type": "revenue", "external_id": "ch_3", "amount": 9_999, "currency": "usd", "paid": False},
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    new_revenue = next(k for k in resp.json()["kpis"] if k["kpi"] == "new_revenue")
    assert new_revenue["value"] == 50.0
    assert new_revenue["missing_reason"] is None


def test_open_pipeline_value_sums_open_hubspot_deals():
    company = _create_company()
    upsert_record(
        company["id"], "hubspot", "deal", "d1",
        {"record_type": "deal", "external_id": "d1", "name": "Deal 1", "stage_id": "qualified", "amount": "1000"},
    )
    upsert_record(
        company["id"], "hubspot", "deal", "d2",
        {"record_type": "deal", "external_id": "d2", "name": "Deal 2", "stage_id": "closedwon", "amount": "5000"},
    )
    upsert_record(
        company["id"], "hubspot", "deal", "d3",
        {"record_type": "deal", "external_id": "d3", "name": "Deal 3", "stage_id": "closedlost", "amount": "2000"},
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    open_pipeline = next(k for k in resp.json()["kpis"] if k["kpi"] == "open_pipeline_value")
    assert open_pipeline["value"] == 1000.0
    assert open_pipeline["missing_reason"] is None


def test_new_leads_counts_hubspot_leads():
    company = _create_company()
    upsert_record(
        company["id"], "hubspot", "lead", "c1",
        {"record_type": "lead", "external_id": "c1", "email": "a@example.com", "first_name": "A"},
    )
    upsert_record(
        company["id"], "hubspot", "lead", "c2",
        {"record_type": "lead", "external_id": "c2", "email": "b@example.com", "first_name": "B"},
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    new_leads = next(k for k in resp.json()["kpis"] if k["kpi"] == "new_leads")
    assert new_leads["value"] == 2
    assert new_leads["missing_reason"] is None


def test_grr_is_missing_when_no_subscriptions_existed_at_period_start():
    """Reuses app.metrics.retention.calculate_retention as-is (SD-27,
    already merged) — a company with no active starting MRR cannot have
    GRR computed, same missing-not-zero rule that module already
    enforces."""
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis")

    grr = next(k for k in resp.json()["kpis"] if k["kpi"] == "grr")
    assert grr["value"] is None
    assert grr["missing_reason"] is not None


def test_grr_is_computed_when_subscriptions_existed_at_period_start():
    company = _create_company()
    old_sub = _active_subscription("sub_1", amount=10_000, created="2020-01-01T00:00:00+00:00")
    upsert_record(company["id"], "stripe", "subscription", "sub_1", old_sub)

    resp = client.get(f"/companies/{company['id']}/kpis")

    grr = next(k for k in resp.json()["kpis"] if k["kpi"] == "grr")
    assert grr["value"] is not None
    assert grr["missing_reason"] is None


def test_goal_is_none_and_status_is_unknown_until_a_goal_is_set():
    """SD-24 (set/change a goal) is a separate, still-open story — this
    story must never fabricate a goal or a status computed against one
    that doesn't exist."""
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())

    resp = client.get(f"/companies/{company['id']}/kpis")

    for kpi in resp.json()["kpis"]:
        assert kpi["goal"] is None
        assert kpi["status"] == "unknown"


def test_change_is_none_on_the_first_ever_reading():
    """SD-23 (weekly change) is a separate, still-open story. This
    story's extensibility hook (app/stores/kpi_history.py) still gets a
    reading recorded on every call, but with only one reading on record
    there is nothing to diff against — change must be None, not 0."""
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["change"] is None


def test_change_reflects_the_prior_recorded_reading_on_a_later_call():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))
    client.get(f"/companies/{company['id']}/kpis")

    upsert_record(company["id"], "stripe", "subscription", "sub_2", _active_subscription("sub_2", amount=5_000))
    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["change"] == 50.0


def test_unknown_company_returns_404():
    resp = client.get("/companies/does-not-exist/kpis")
    assert resp.status_code == 404


def test_scorecard_is_scoped_strictly_by_company_id_row_level_security():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    upsert_record(company_a["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))
    upsert_record(company_b["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=99_999))

    resp_a = client.get(f"/companies/{company_a['id']}/kpis")
    resp_b = client.get(f"/companies/{company_b['id']}/kpis")

    mrr_a = next(k for k in resp_a.json()["kpis"] if k["kpi"] == "mrr")
    mrr_b = next(k for k in resp_b.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr_a["value"] == 100.0
    assert mrr_b["value"] == 999.99


def test_status_is_on_track_when_value_meets_or_exceeds_a_stored_goal():
    """`app/stores/kpis.py`'s goal_for is this story's extensibility hook
    for SD-24 ("set a goal") — written to directly here since SD-24 has
    no endpoint yet, exactly how SD-24's future PATCH will populate it."""
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))
    kpi_goals_store[(company["id"], "mrr")] = 50.0

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["goal"] == 50.0
    assert mrr["status"] == "on_track"


def test_status_is_behind_when_value_is_below_a_stored_goal():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))
    kpi_goals_store[(company["id"], "mrr")] = 500.0

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["goal"] == 500.0
    assert mrr["status"] == "behind"


def test_mrr_skips_a_subscription_with_an_unrecognized_billing_interval():
    """An interval this module cannot normalize to monthly (e.g.
    "week") is unreadable, not guessed — it contributes 0, same as a
    missing amount, rather than crashing or being treated as monthly."""
    company = _create_company()
    weekly = _active_subscription("sub_1", amount=10_000)
    weekly["interval"] = "week"
    upsert_record(company["id"], "stripe", "subscription", "sub_1", weekly)

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["value"] == 0.0
    assert mrr["missing_reason"] is None


def test_mrr_skips_a_subscription_with_a_non_numeric_amount():
    company = _create_company()
    bad = _active_subscription("sub_1")
    bad["amount"] = "not-a-number"
    upsert_record(company["id"], "stripe", "subscription", "sub_1", bad)

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["value"] == 0.0


def test_mrr_skips_a_subscription_with_a_missing_amount():
    company = _create_company()
    no_amount = _active_subscription("sub_1")
    no_amount["amount"] = None
    upsert_record(company["id"], "stripe", "subscription", "sub_1", no_amount)

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["value"] == 0.0
    assert mrr["missing_reason"] is None


def test_mrr_normalizes_an_annual_subscription_to_monthly():
    company = _create_company()
    annual = _active_subscription("sub_1", amount=120_000, interval="year")
    upsert_record(company["id"], "stripe", "subscription", "sub_1", annual)

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["value"] == 100.0


def test_new_revenue_skips_a_paid_charge_with_a_missing_amount():
    company = _create_company()
    upsert_record(
        company["id"], "stripe", "revenue", "ch_1",
        {"record_type": "revenue", "external_id": "ch_1", "amount": None, "currency": "usd", "paid": True},
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    new_revenue = next(k for k in resp.json()["kpis"] if k["kpi"] == "new_revenue")
    assert new_revenue["value"] == 0.0
    assert new_revenue["missing_reason"] is None


def test_new_revenue_skips_a_paid_charge_with_a_non_numeric_amount():
    company = _create_company()
    upsert_record(
        company["id"], "stripe", "revenue", "ch_1",
        {"record_type": "revenue", "external_id": "ch_1", "amount": "oops", "currency": "usd", "paid": True},
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    new_revenue = next(k for k in resp.json()["kpis"] if k["kpi"] == "new_revenue")
    assert new_revenue["value"] == 0.0


def test_open_pipeline_value_skips_a_deal_with_a_missing_amount():
    company = _create_company()
    upsert_record(
        company["id"], "hubspot", "deal", "d1",
        {"record_type": "deal", "external_id": "d1", "name": "Deal 1", "stage_id": "qualified", "amount": None},
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    open_pipeline = next(k for k in resp.json()["kpis"] if k["kpi"] == "open_pipeline_value")
    assert open_pipeline["value"] == 0.0
    assert open_pipeline["missing_reason"] is None


def test_open_pipeline_value_skips_a_deal_with_a_non_numeric_amount():
    company = _create_company()
    upsert_record(
        company["id"], "hubspot", "deal", "d1",
        {"record_type": "deal", "external_id": "d1", "name": "Deal 1", "stage_id": "qualified", "amount": "oops"},
    )

    resp = client.get(f"/companies/{company['id']}/kpis")

    open_pipeline = next(k for k in resp.json()["kpis"] if k["kpi"] == "open_pipeline_value")
    assert open_pipeline["value"] == 0.0


def test_requires_authentication():
    app.dependency_overrides.pop(require_ainative_user, None)
    try:
        resp = client.get("/companies/any-id/kpis")
        assert resp.status_code == 401
    finally:
        app.dependency_overrides[require_ainative_user] = _override_verified_user
