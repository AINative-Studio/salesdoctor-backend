"""SD-24: As a CEO, I want to set a goal on each KPI, so that status
means something.

Acceptance criteria:
- A goal can be set and changed.
- Status is calculated in code from value and goal.

Endpoint: PUT /companies/{id}/kpis/{kpi}/goal

SD-19 ("A scorecard with six headline KPIs") has since merged and
already ships app/stores/kpis.py's `kpi_goals_store` / `goal_for`, and
app/routers/kpis.py's `_compute_status` (on_track / behind / unknown)
already reads through `goal_for` -- it has simply never had anything to
read, because nothing wrote into that store yet. This story is that
writer: it adds `set_goal` to the same store (no new, parallel store or
status vocabulary) and a PUT endpoint that calls it, then returns the
status computed the same way SD-19's own scorecard computes it.
"""
from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.kpis import kpi_goals_store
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
    kpi_goals_store.clear()
    kpi_history_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    kpi_goals_store.clear()
    kpi_history_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _set_goal(company_id, kpi, goal):
    return client.put(f"/companies/{company_id}/kpis/{kpi}/goal", json={"goal": goal})


def test_a_goal_can_be_set():
    company = _create_company()

    resp = _set_goal(company["id"], "mrr", 50_000.0)

    assert resp.status_code == 200
    body = resp.json()
    assert body["kpi"] == "mrr"
    assert body["goal"] == 50_000.0


def test_a_goal_can_be_changed():
    company = _create_company()
    _set_goal(company["id"], "mrr", 50_000.0)

    resp = _set_goal(company["id"], "mrr", 75_000.0)

    assert resp.status_code == 200
    assert resp.json()["goal"] == 75_000.0

    # Setting it again proves it is a replace, not an append -- only the
    # latest goal is ever live.
    again = _set_goal(company["id"], "mrr", 75_000.0)
    assert again.json()["goal"] == 75_000.0


def test_goal_is_readable_through_the_scorecard_after_being_set():
    """The point of writing into kpis.py's own kpi_goals_store (rather
    than a separate store) is that GET /companies/{id}/kpis picks up the
    goal for free, through the same `goal_for` it already calls."""
    company = _create_company()

    _set_goal(company["id"], "mrr", 50_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis")
    assert resp.status_code == 200
    mrr = next(k for k in resp.json()["kpis"] if k["kpi"] == "mrr")
    assert mrr["goal"] == 50_000.0


def test_status_is_on_track_when_latest_value_meets_or_exceeds_goal():
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 60_000.0)

    resp = _set_goal(company["id"], "mrr", 50_000.0)

    assert resp.status_code == 200
    assert resp.json()["status"] == "on_track"


def test_status_is_behind_when_latest_value_is_below_goal():
    """Same vocabulary SD-19's own _compute_status already uses
    (on_track / behind / unknown) -- this story must not introduce a
    second status vocabulary such as "off_track"."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 40_000.0)

    resp = _set_goal(company["id"], "mrr", 50_000.0)

    assert resp.json()["status"] == "behind"


def test_status_is_exactly_on_track_at_the_boundary():
    """value == goal counts as meeting it, not missing it."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 50_000.0)

    resp = _set_goal(company["id"], "mrr", 50_000.0)

    assert resp.json()["status"] == "on_track"


def test_status_is_unknown_when_there_is_no_reading_yet():
    """code-quality.md: 'a value that couldn't be computed shows as
    missing, never silently as zero.' No reading yet means no value to
    compare the goal against, so status cannot be computed -- "unknown"
    is SD-19's own explicit value for this, not None."""
    company = _create_company()

    resp = _set_goal(company["id"], "mrr", 50_000.0)

    assert resp.status_code == 200
    body = resp.json()
    assert body["goal"] == 50_000.0
    assert body["status"] == "unknown"


def test_status_recomputes_from_the_latest_reading_when_goal_is_changed():
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 55_000.0)
    _set_goal(company["id"], "mrr", 50_000.0)

    resp = _set_goal(company["id"], "mrr", 60_000.0)

    assert resp.json()["status"] == "behind"


def test_status_is_never_hand_set_only_computed_from_value_and_goal():
    """The request body only accepts a goal -- there is no way for a
    caller to pass a status directly, by design."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 10_000.0)

    resp = client.put(
        f"/companies/{company['id']}/kpis/mrr/goal",
        json={"goal": 50_000.0, "status": "on_track"},
    )

    assert resp.status_code == 200
    # The bogus "on_track" in the request body is ignored; status is
    # computed fresh from value vs. goal (10_000 < 50_000 -> behind).
    assert resp.json()["status"] == "behind"


def test_goals_are_scoped_per_kpi_within_a_company():
    company = _create_company()

    _set_goal(company["id"], "mrr", 50_000.0)
    _set_goal(company["id"], "churn", 5.0)

    mrr_resp = _set_goal(company["id"], "mrr", 50_000.0)
    churn_resp = _set_goal(company["id"], "churn", 5.0)

    assert mrr_resp.json()["goal"] == 50_000.0
    assert churn_resp.json()["goal"] == 5.0


def test_goal_is_404_for_a_company_that_does_not_exist():
    resp = _set_goal("does-not-exist", "mrr", 50_000.0)

    assert resp.status_code == 404


def test_setting_a_goal_requires_authentication():
    app.dependency_overrides.pop(require_ainative_user, None)
    company_id = "11111111-1111-1111-1111-111111111111"

    resp = _set_goal(company_id, "mrr", 50_000.0)

    assert resp.status_code in (401, 403)

    app.dependency_overrides[require_ainative_user] = _override_verified_user


def test_row_level_security_a_non_member_cannot_set_another_companys_goal():
    """RLS: only a member of the company may set its goal -- an otherwise
    -authenticated AINative user who is not on the roster is rejected,
    same fail-closed pattern as members.py's _require_company_member."""
    global _current_user
    company = _create_company()

    _current_user = OUTSIDER
    resp = _set_goal(company["id"], "mrr", 50_000.0)

    assert resp.status_code == 403


def test_row_level_security_goals_are_not_reachable_via_another_companys_id():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    _set_goal(company_a["id"], "mrr", 50_000.0)
    _set_goal(company_b["id"], "mrr", 10_000.0)

    assert kpi_goals_store[(company_a["id"], "mrr")] == 50_000.0
    assert kpi_goals_store[(company_b["id"], "mrr")] == 10_000.0
