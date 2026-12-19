"""SD-23: As a user, I want weekly changes on every KPI, so that I see
what improved or slipped.

Acceptance criteria (issue #25):
- Each KPI shows the change since last week.
- Up and down are marked.
- A first week shows no change and not zero.

Endpoint: GET /companies/{id}/kpis/changes

"Code to reuse" on the issue names smb-dash's
src/lib/kpi/deltaUtils.ts (getDeltaDirection, formatDeltaPercent,
formatDeltaAbsolute) -- that directory does not exist in this backend
checkout (confirmed: no smb-dash/ anywhere in this repo), so there is no
TS file to literally port here; the only portable part of that note --
"no change not zero" -- is the same missing-shaped-state rule
app/routers/kpi_trend.py's `comparison: Comparison | None` already
established for SD-22 (code-quality.md: "a value that couldn't be
computed shows as missing, never silently as zero"). This story reuses
that rule and that endpoint's auth/visibility helpers, applied across
every KPI this company has recorded history for, instead of one KPI at
a time.

This endpoint reuses app/stores/kpi_history.py's existing store (SD-22)
rather than inventing a parallel one -- see that module's docstring: no
fixed "headline KPI" registry exists in this repo, so "every KPI" means
every KPI name this company has at least one recorded reading for.
"""
from datetime import date

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.investors import investors_store
from app.stores.kpi_history import kpi_history_store, record_reading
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

INVESTOR = {
    "status": "READY",
    "email": "paul@investor.example.com",
    "user_id": "33333333-3333-3333-3333-333333333333",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

STRANGER = {
    "status": "READY",
    "email": "stranger@example.com",
    "user_id": "44444444-4444-4444-4444-444444444444",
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
    members_store.clear()
    investors_store.clear()
    kpi_history_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    kpi_history_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _invite_investor(company_id, email=INVESTOR["email"]):
    resp = client.post(f"/companies/{company_id}/investors", json={"email": email})
    assert resp.status_code == 201
    return resp.json()


def test_changes_marks_a_kpi_up_when_latest_reading_rose():
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 7), 10_000.0)
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    assert resp.status_code == 200
    changes = {c["kpi"]: c for c in resp.json()["kpis"]}
    mrr = changes["mrr"]
    assert mrr["direction"] == "up"
    assert mrr["current_value"] == 12_000.0
    assert mrr["previous_value"] == 10_000.0
    assert mrr["absolute_delta"] == 2_000.0
    assert mrr["percent_delta"] == 20.0


def test_changes_marks_a_kpi_down_when_latest_reading_fell():
    company = _create_company()
    record_reading(company["id"], "churn", date(2026, 12, 7), 5.0)
    record_reading(company["id"], "churn", date(2026, 12, 14), 3.0)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    churn = {c["kpi"]: c for c in resp.json()["kpis"]}["churn"]
    assert churn["direction"] == "down"
    assert churn["absolute_delta"] == -2.0


def test_changes_marks_flat_when_value_is_unchanged_week_over_week():
    company = _create_company()
    record_reading(company["id"], "nps", date(2026, 12, 7), 42.0)
    record_reading(company["id"], "nps", date(2026, 12, 14), 42.0)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    nps = {c["kpi"]: c for c in resp.json()["kpis"]}["nps"]
    assert nps["direction"] == "flat"
    assert nps["absolute_delta"] == 0.0


def test_changes_shows_no_change_not_zero_for_a_kpi_with_only_one_weeks_history():
    """AC: 'A first week shows no change and not zero.' A KPI with no
    prior week recorded has nothing to compare against -- this must be a
    distinct, explicit 'no_change' state, never a fabricated 0 delta
    dressed up as 'flat' (code-quality.md: 'a value that couldn't be
    computed shows as missing, never silently as zero')."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    mrr = {c["kpi"]: c for c in resp.json()["kpis"]}["mrr"]
    assert mrr["direction"] == "no_change"
    assert mrr["current_value"] == 12_000.0
    assert mrr["previous_value"] is None
    assert mrr["absolute_delta"] is None
    assert mrr["percent_delta"] is None


def test_changes_direction_is_distinct_from_flat_never_conflated():
    """'no_change' (no prior week exists) and 'flat' (a prior week exists
    and the value happened to stay the same) must never be reported as
    the same direction value -- the first is a missing-history state, the
    second is a real, computed zero-delta comparison."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    record_reading(company["id"], "nps", date(2026, 12, 7), 42.0)
    record_reading(company["id"], "nps", date(2026, 12, 14), 42.0)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")
    changes = {c["kpi"]: c for c in resp.json()["kpis"]}

    assert changes["mrr"]["direction"] == "no_change"
    assert changes["nps"]["direction"] == "flat"
    assert changes["mrr"]["direction"] != changes["nps"]["direction"]


def test_changes_covers_every_kpi_this_company_has_recorded_history_for():
    """AC: 'weekly changes on every KPI' -- the response is not scoped to
    one KPI name the caller passes in; it is every KPI this company has
    at least one recorded reading for (no fixed headline-KPI registry
    exists in this repo -- see app/stores/kpi_history.py)."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    record_reading(company["id"], "churn", date(2026, 12, 14), 3.0)
    record_reading(company["id"], "nps", date(2026, 12, 14), 42.0)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    kpi_names = {c["kpi"] for c in resp.json()["kpis"]}
    assert kpi_names == {"mrr", "churn", "nps"}


def test_changes_percent_delta_is_null_when_previous_value_is_zero():
    """Same divide-by-zero guard as SD-22's trend endpoint -- never a
    crash, never a fabricated percent."""
    company = _create_company()
    record_reading(company["id"], "new_kpi", date(2026, 12, 7), 0.0)
    record_reading(company["id"], "new_kpi", date(2026, 12, 14), 5.0)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    changes = {c["kpi"]: c for c in resp.json()["kpis"]}["new_kpi"]
    assert changes["direction"] == "up"
    assert changes["percent_delta"] is None


def test_changes_returns_empty_list_for_a_company_with_no_kpi_history_yet():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    assert resp.status_code == 200
    assert resp.json()["kpis"] == []


def test_changes_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/kpis/changes")
    assert resp.status_code == 404


def test_changes_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    assert resp.status_code == 401


def test_changes_rejects_an_unrelated_authenticated_user():
    """Same real gap SD-81 closed on the trend endpoint: being signed in
    is not enough. Only a member or an active invited investor may read
    a company's numbers."""
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    _current_user = STRANGER
    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    assert resp.status_code == 403


def test_changes_owner_member_can_read_no_regression():
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    assert resp.status_code == 200


def test_changes_invited_investor_can_read():
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    _invite_investor(company["id"])

    _current_user = INVESTOR
    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    assert resp.status_code == 200
    assert {c["kpi"] for c in resp.json()["kpis"]} == {"mrr"}


def test_changes_revoked_investor_immediately_loses_read_access():
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    investor = _invite_investor(company["id"])

    _current_user = INVESTOR
    assert client.get(f"/companies/{company['id']}/kpis/changes").status_code == 200

    _current_user = OWNER
    revoke_resp = client.delete(
        f"/companies/{company['id']}/investors/{investor['id']}"
    )
    assert revoke_resp.status_code == 204

    _current_user = INVESTOR
    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    assert resp.status_code == 403


def test_changes_filters_out_kpis_an_investor_has_not_been_given_visibility_into():
    """SD-80b parity: an investor whose owner has restricted
    visible_sections sees only the KPIs currently toggled visible -- not
    a 403 of the whole endpoint (unlike a non-member/non-investor), since
    this is a multi-KPI response and other KPIs may still be shared. A
    company member is exempt from this narrowing, same as kpi_trend.py."""
    global _current_user
    from app.stores.investors import set_visible_sections

    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    record_reading(company["id"], "churn", date(2026, 12, 14), 3.0)
    investor = _invite_investor(company["id"])
    set_visible_sections(company["id"], investor["id"], ["mrr"])

    _current_user = INVESTOR
    resp = client.get(f"/companies/{company['id']}/kpis/changes")

    assert resp.status_code == 200
    assert {c["kpi"] for c in resp.json()["kpis"]} == {"mrr"}

    _current_user = OWNER
    owner_resp = client.get(f"/companies/{company['id']}/kpis/changes")
    assert {c["kpi"] for c in owner_resp.json()["kpis"]} == {"mrr", "churn"}


def test_changes_is_scoped_to_its_own_company_row_level_security():
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    record_reading(company_a["id"], "mrr", date(2026, 12, 14), 99_000.0)

    resp = client.get(f"/companies/{company_b['id']}/kpis/changes")

    assert resp.status_code == 200
    assert resp.json()["kpis"] == []


def test_is_section_visible_to_caller_returns_true_for_a_non_member_non_investor():
    """Direct unit coverage of the private helper's own not-an-active-
    investor branch. In the real request flow this is unreachable
    through the HTTP endpoint -- _require_member_or_active_investor
    already 403s before this helper ever runs, so by the time it's
    called the caller is guaranteed to be a member or an active
    investor (same precedent as kpi_trend.py's own
    test_require_section_visible_to_investor_... test). This line only
    guards a caller who stopped being an active investor in the moment
    between the two checks (e.g. revoked concurrently) -- defensive, not
    reachable through a normal request, but still a real branch this
    function's own logic defines."""
    from app.routers.kpi_changes import _is_section_visible_to_caller

    company = _create_company()
    neither_member_nor_investor = {"email": "nobody@example.com"}

    assert _is_section_visible_to_caller(
        company["id"], "mrr", neither_member_nor_investor
    )
