"""SD-21: As a user, I want role views, so that I see what matters for
my job.

Acceptance criteria under test:
- Four views work: Executive, Sales, Marketing and Implementation and CS.
- All four read the same data.
- Switching a view changes no number.

Endpoint: GET /companies/{id}/kpis?role={role}

Adapts smb-dash/src/lib/kpi/metricUtils.ts's getMetricsByCategory /
getExecutiveMetrics pattern (cited in the issue's "Code to reuse" note)
on top of SD-19's already-merged scorecard endpoint
(app/routers/kpis.py, app/metrics/headline_kpis.py): this story is a
pure category filter over that same six-KPI payload, never a second
calculation path. See app/metrics/role_views.py for the role -> KPI
category mapping and its reuse-adaptation note.

Row-level security: role filtering happens after the company-scoped
scorecard is computed, so a role view can never cross company_id scope
by construction; this file includes a dedicated cross-tenant test to
prove it stays true end-to-end through this endpoint.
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


def _seed_all_sources(company_id):
    upsert_record(company_id, "stripe", "subscription", "sub_1", _active_subscription("sub_1", amount=10_000))
    upsert_record(
        company_id, "stripe", "revenue", "ch_1",
        {"record_type": "revenue", "external_id": "ch_1", "amount": 2_000, "currency": "usd", "paid": True},
    )
    upsert_record(
        company_id, "hubspot", "deal", "d1",
        {"record_type": "deal", "external_id": "d1", "name": "Deal 1", "stage_id": "qualified", "amount": "1000"},
    )
    upsert_record(
        company_id, "hubspot", "lead", "c1",
        {"record_type": "lead", "external_id": "c1", "email": "a@example.com", "first_name": "A"},
    )


def test_no_role_param_returns_all_six_kpis_unchanged():
    """Default behavior (no role query param) must be exactly SD-19's
    existing response -- this story must not change the no-role case."""
    company = _create_company()
    _seed_all_sources(company["id"])

    resp = client.get(f"/companies/{company['id']}/kpis")

    assert resp.status_code == 200
    assert len(resp.json()["kpis"]) == 6


def test_executive_role_view_returns_its_mapped_kpis():
    company = _create_company()
    _seed_all_sources(company["id"])

    resp = client.get(f"/companies/{company['id']}/kpis", params={"role": "executive"})

    assert resp.status_code == 200
    kpi_keys = {kpi["kpi"] for kpi in resp.json()["kpis"]}
    assert kpi_keys == {"mrr", "new_revenue", "active_customers", "grr"}


def test_sales_role_view_returns_its_mapped_kpis():
    company = _create_company()
    _seed_all_sources(company["id"])

    resp = client.get(f"/companies/{company['id']}/kpis", params={"role": "sales"})

    assert resp.status_code == 200
    kpi_keys = {kpi["kpi"] for kpi in resp.json()["kpis"]}
    assert kpi_keys == {"open_pipeline_value", "new_leads", "active_customers"}


def test_marketing_role_view_returns_its_mapped_kpis():
    company = _create_company()
    _seed_all_sources(company["id"])

    resp = client.get(f"/companies/{company['id']}/kpis", params={"role": "marketing"})

    assert resp.status_code == 200
    kpi_keys = {kpi["kpi"] for kpi in resp.json()["kpis"]}
    assert kpi_keys == {"new_leads", "open_pipeline_value"}


def test_implementation_and_cs_role_view_returns_its_mapped_kpis():
    company = _create_company()
    _seed_all_sources(company["id"])

    resp = client.get(f"/companies/{company['id']}/kpis", params={"role": "implementation_and_cs"})

    assert resp.status_code == 200
    kpi_keys = {kpi["kpi"] for kpi in resp.json()["kpis"]}
    assert kpi_keys == {"active_customers", "grr"}


def test_all_four_role_views_report_identical_values_for_shared_kpis():
    """AC: 'All four read the same data' / 'Switching a view changes no
    number.' A KPI appearing in more than one role view (e.g.
    active_customers in executive, sales, and implementation_and_cs)
    must report the exact same value, goal, status, source, label and
    missing_reason in every view it appears in -- the filter changes
    which KPIs show, never any KPI's content.

    `change` is intentionally excluded from this comparison: it is
    SD-22/SD-19's own already-existing, call-count-dependent field (each
    call appends a new history reading and diffs against the prior one,
    by design, regardless of this story), not something SD-21's role
    filter touches or is responsible for holding stable across repeated
    HTTP calls.
    """
    company = _create_company()
    _seed_all_sources(company["id"])
    stable_fields = ("value", "goal", "status", "source", "label", "missing_reason")

    unfiltered = client.get(f"/companies/{company['id']}/kpis").json()["kpis"]
    by_kpi = {k["kpi"]: {field: k[field] for field in stable_fields} for k in unfiltered}

    for role in ("executive", "sales", "marketing", "implementation_and_cs"):
        resp = client.get(f"/companies/{company['id']}/kpis", params={"role": role})
        assert resp.status_code == 200
        for kpi in resp.json()["kpis"]:
            actual = {field: kpi[field] for field in stable_fields}
            assert actual == by_kpi[kpi["kpi"]]


def test_unknown_role_returns_422():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis", params={"role": "finance"})

    assert resp.status_code == 422


def test_role_view_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/kpis", params={"role": "executive"})
    assert resp.status_code == 404


def test_role_view_is_scoped_strictly_by_company_id_row_level_security():
    """Row-level security (DoD requirement): a role view for company A
    must never surface company B's KPI values, even though both
    companies expose the same role-view shape."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    upsert_record(company_a["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))
    upsert_record(company_b["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=99_999))

    resp_a = client.get(f"/companies/{company_a['id']}/kpis", params={"role": "executive"})
    resp_b = client.get(f"/companies/{company_b['id']}/kpis", params={"role": "executive"})

    mrr_a = next(k for k in resp_a.json()["kpis"] if k["kpi"] == "mrr")
    mrr_b = next(k for k in resp_b.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr_a["value"] == 100.0
    assert mrr_b["value"] == 999.99


def test_role_view_requires_authentication():
    app.dependency_overrides.pop(require_ainative_user, None)
    try:
        resp = client.get("/companies/any-id/kpis", params={"role": "executive"})
        assert resp.status_code == 401
    finally:
        app.dependency_overrides[require_ainative_user] = _override_verified_user
