"""SD-51: As a founder, I want to choose five or six headline KPIs, so
that the scorecard shows what we track.

Acceptance criteria under test:
- Five or six KPIs can be picked from the available set.
- The scorecard shows the chosen ones with their goals.

Endpoint: PUT /companies/{id}/headline-kpis

Scope (see app/routers/headline_kpi_selection.py's module docstring for
the full reasoning): "the available set" is app/metrics/headline_kpis's
existing fixed six HEADLINE_KPIS -- mrr, new_revenue, active_customers,
open_pipeline_value, new_leads, grr -- never a broader, uncomputed
catalog. "Choose five or six" means picking 5 of those 6 keys (dropping
exactly one) or keeping all 6.

Row-level security: a selection is scoped strictly by company_id and
gated on company membership (same fail-closed pattern as
app/routers/kpi_goals.py) -- this file includes dedicated tests proving
a non-member cannot set another company's selection, and one company's
selection never leaks through another company's id.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record
from app.stores.headline_kpi_selection import headline_kpi_selection_store
from app.stores.kpi_history import kpi_history_store
from app.stores.kpis import kpi_goals_store
from app.stores.members import members_store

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

OUTSIDER = {
    "status": "READY",
    "email": "outsider@example.com",
    "user_id": "22222222-2222-2222-2222-222222222222",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

_current_user = OWNER


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = OWNER
    companies_store.clear()
    crm_records_store.clear()
    kpi_history_store.clear()
    kpi_goals_store.clear()
    headline_kpi_selection_store.clear()
    members_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()
    kpi_history_store.clear()
    kpi_goals_store.clear()
    headline_kpi_selection_store.clear()
    members_store.clear()


def _create_company(name="Acme Inc"):
    """POST /companies (SD-05) already adds the creator to members_store
    as that company's first member -- no separate roster setup needed
    here, same as tests/test_kpi_goals.py's own _create_company."""
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _set_headline_kpis(company_id, kpis):
    return client.put(f"/companies/{company_id}/headline-kpis", json={"kpis": kpis})


ALL_SIX = [
    "mrr",
    "new_revenue",
    "active_customers",
    "open_pipeline_value",
    "new_leads",
    "grr",
]


def test_five_kpis_can_be_chosen():
    company = _create_company()
    chosen = ALL_SIX[:5]

    resp = _set_headline_kpis(company["id"], chosen)

    assert resp.status_code == 200
    assert set(resp.json()["kpis"]) == set(chosen)


def test_six_kpis_can_be_chosen():
    company = _create_company()

    resp = _set_headline_kpis(company["id"], ALL_SIX)

    assert resp.status_code == 200
    assert set(resp.json()["kpis"]) == set(ALL_SIX)


def test_response_is_in_headline_kpis_fixed_display_order_regardless_of_submitted_order():
    company = _create_company()
    submitted = ["grr", "mrr", "new_leads", "active_customers", "new_revenue"]

    resp = _set_headline_kpis(company["id"], submitted)

    assert resp.status_code == 200
    assert resp.json()["kpis"] == [
        "mrr", "new_revenue", "active_customers", "new_leads", "grr",
    ]


def test_a_selection_can_be_changed():
    company = _create_company()
    _set_headline_kpis(company["id"], ALL_SIX[:5])

    resp = _set_headline_kpis(company["id"], ALL_SIX[1:])

    assert resp.status_code == 200
    assert set(resp.json()["kpis"]) == set(ALL_SIX[1:])


def test_four_kpis_is_rejected_with_422():
    company = _create_company()

    resp = _set_headline_kpis(company["id"], ALL_SIX[:4])

    assert resp.status_code == 422


def test_zero_kpis_is_rejected_with_422():
    company = _create_company()

    resp = _set_headline_kpis(company["id"], [])

    assert resp.status_code == 422


def test_all_kpis_cannot_exceed_six():
    """There are only six keys in HEADLINE_KPIS, so a seventh submitted
    key is always also an unknown key -- but this test pins the count
    boundary itself: seven keys, even if real ones were repeated to
    reach it, must still be rejected as too many."""
    company = _create_company()

    resp = _set_headline_kpis(company["id"], ALL_SIX + ["mrr"])

    assert resp.status_code == 422


def test_an_unknown_kpi_key_is_rejected_with_422():
    company = _create_company()
    invalid = ALL_SIX[:4] + ["churn_risk_score"]

    resp = _set_headline_kpis(company["id"], invalid)

    assert resp.status_code == 422


def test_a_kpi_key_from_another_metrics_module_is_rejected():
    """Scoping guardrail: account_health/churn_risk/funnel/retention
    etc. are explicitly out of scope for this story -- only
    HEADLINE_KPIS's own six keys are a valid choice, even though other
    modules compute real metrics under other names."""
    company = _create_company()
    invalid = ALL_SIX[:4] + ["account_health_score"]

    resp = _set_headline_kpis(company["id"], invalid)

    assert resp.status_code == 422


def test_company_not_found_returns_404():
    resp = _set_headline_kpis("does-not-exist", ALL_SIX[:5])

    assert resp.status_code == 404


def test_requires_authentication():
    app.dependency_overrides.pop(require_ainative_user, None)
    try:
        resp = _set_headline_kpis("any-id", ALL_SIX[:5])
        assert resp.status_code == 401
    finally:
        app.dependency_overrides[require_ainative_user] = _override_verified_user


def test_row_level_security_a_non_member_cannot_set_another_companys_selection():
    """RLS: only a member of the company may choose its headline KPIs --
    same fail-closed pattern as app/routers/kpi_goals.py."""
    global _current_user
    company = _create_company()

    _current_user = OUTSIDER
    resp = _set_headline_kpis(company["id"], ALL_SIX[:5])

    assert resp.status_code == 403


def test_row_level_security_selections_are_not_reachable_via_another_companys_id():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    _set_headline_kpis(company_a["id"], ALL_SIX[:5])
    _set_headline_kpis(company_b["id"], ["mrr", "grr", "new_leads", "active_customers", "new_revenue", "open_pipeline_value"])

    assert set(headline_kpi_selection_store[company_a["id"]]) == set(ALL_SIX[:5])
    assert set(headline_kpi_selection_store[company_b["id"]]) == set(ALL_SIX)


# --- Scorecard filtering (GET /companies/{id}/kpis) ---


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


def test_scorecard_shows_all_six_kpis_when_no_selection_has_ever_been_set():
    """AC/default: a company that never calls PUT /headline-kpis must
    still see a scorecard -- never zero KPIs by default."""
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis")

    assert resp.status_code == 200
    assert len(resp.json()["kpis"]) == 6


def test_scorecard_shows_only_the_five_chosen_kpis_after_a_selection_is_set():
    company = _create_company()
    chosen = ["mrr", "new_revenue", "active_customers", "new_leads", "grr"]
    _set_headline_kpis(company["id"], chosen)

    resp = client.get(f"/companies/{company['id']}/kpis")

    assert resp.status_code == 200
    kpi_keys = {kpi["kpi"] for kpi in resp.json()["kpis"]}
    assert kpi_keys == set(chosen)
    assert "open_pipeline_value" not in kpi_keys


def test_scorecard_shows_the_six_chosen_kpis_when_all_six_are_explicitly_selected():
    company = _create_company()
    _set_headline_kpis(company["id"], ALL_SIX)

    resp = client.get(f"/companies/{company['id']}/kpis")

    assert resp.status_code == 200
    assert len(resp.json()["kpis"]) == 6


def test_scorecard_shows_each_chosen_kpis_goal():
    """AC: 'The scorecard shows the chosen ones with their goals.' A
    goal set via SD-24's existing PUT /kpis/{kpi}/goal must still show up
    on the filtered scorecard for a KPI that was kept."""
    company = _create_company()
    _set_headline_kpis(company["id"], ["mrr", "new_revenue", "active_customers", "new_leads", "grr"])
    kpi_goals_store[(company["id"], "mrr")] = 50_000.0

    resp = client.get(f"/companies/{company['id']}/kpis")

    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["goal"] == 50_000.0


def test_dropped_kpis_value_is_never_included_even_if_it_was_computed():
    """Filtering never recomputes anything, it only removes entries --
    proving the dropped KPI's real underlying data existed and was
    simply excluded, not that it had nothing to show."""
    company = _create_company()
    upsert_record(company["id"], "hubspot", "deal", "d1", {
        "record_type": "deal", "external_id": "d1", "name": "Deal 1",
        "stage_id": "qualified", "amount": "1000",
    })
    _set_headline_kpis(company["id"], ["mrr", "new_revenue", "active_customers", "new_leads", "grr"])

    resp = client.get(f"/companies/{company['id']}/kpis")

    kpi_keys = {kpi["kpi"] for kpi in resp.json()["kpis"]}
    assert "open_pipeline_value" not in kpi_keys


def test_selection_filter_is_scoped_strictly_by_company_id_row_level_security():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    _set_headline_kpis(company_a["id"], ["mrr", "new_revenue", "active_customers", "new_leads", "grr"])
    # Company B never sets a selection -- it must still see all six,
    # unaffected by company A's choice.

    resp_a = client.get(f"/companies/{company_a['id']}/kpis")
    resp_b = client.get(f"/companies/{company_b['id']}/kpis")

    assert {k["kpi"] for k in resp_a.json()["kpis"]} == {
        "mrr", "new_revenue", "active_customers", "new_leads", "grr",
    }
    assert len(resp_b.json()["kpis"]) == 6


def test_role_view_further_narrows_the_companys_own_chosen_selection():
    """A role filter (SD-21) applied on top of a selection (SD-51) can
    only narrow within the company's own chosen set -- it must never
    bring back a KPI the company explicitly dropped."""
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription())
    # Drop open_pipeline_value, which the "sales" role view would
    # otherwise include.
    _set_headline_kpis(company["id"], ["mrr", "new_revenue", "active_customers", "new_leads", "grr"])

    resp = client.get(f"/companies/{company['id']}/kpis", params={"role": "sales"})

    assert resp.status_code == 200
    kpi_keys = {kpi["kpi"] for kpi in resp.json()["kpis"]}
    assert kpi_keys == {"new_leads", "active_customers"}
    assert "open_pipeline_value" not in kpi_keys


def test_export_always_renders_all_six_kpis_regardless_of_selection():
    """Same precedent SD-21 already set for `role`: a shared export must
    always render the full six-KPI scorecard, unaffected by any one
    viewer's chosen selection."""
    company = _create_company()
    _set_headline_kpis(company["id"], ["mrr", "new_revenue", "active_customers", "new_leads", "grr"])

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "csv"})

    assert resp.status_code == 200
    body = resp.content.decode("utf-8")
    assert "open_pipeline_value" in body
