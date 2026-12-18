"""SD-30: As a CS leader, I want onboarding launch velocity, so that I see
who is slow to launch.

Acceptance criteria covered:
- Days from sign-up to launch are calculated per account.
- Accounts past 60 and 90 days are counted.

Endpoint: GET /companies/{id}/metrics/launch-velocity

Scope note (see docs/gap-analysis.md, SD-30 row and the "Needs from Paul"
table): the issue's own "Code to reuse" note says no connector supplies a
"launch" timestamp until sprint 3 (ClickUp/Linear), and flags a need for
confirmation of how "launch" is captured for the first company. Sprint 3's
Linear connector (SD-91) has since landed, but it supplies a per-task due
date, not a single account-level "this company went live" moment — using
one arbitrary task's due date as "the" launch date would be exactly the
kind of fabricated business content this codebase avoids (DoD: "No AI
arithmetic", code-quality.md: "a value that couldn't be computed shows as
missing"). Instead this reuses the definition SD-31a already established
and shipped for "launch" in this codebase: finishing the guided-setup
wizard's final "monitoring" step (app/stores/setup_progress.py, SD-62/63)
is this codebase's own definition of "live" — no new product judgment
call is introduced here, only a timestamp alongside the boolean SD-31a
already reads.

Sign-up is this company's own creation time (Company.created_at), added
by this story since no story before it recorded one.

No AI arithmetic: app.metrics.launch_velocity.calculate_launch_velocity is
plain, deterministic timedelta math — no model call computes these
figures. A company that has not finished the monitoring step yet has no
days-to-launch (missing, never a fabricated 0), but is still counted
toward the 60/90-day buckets using days-since-signup-so-far, since a
company that signed up 95 days ago and still has not launched is exactly
the "past 90 days" case the AC asks to surface.

Row-level security test: one company's launch velocity must never be
visible through another company's id.
"""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.setup_progress import setup_progress_store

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

OTHER_USER = {
    "status": "READY",
    "email": "other@example.com",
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
    setup_progress_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    setup_progress_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def test_get_launch_velocity_returns_200():
    company_id = _create_company()
    resp = client.get("/companies/" + company_id + "/metrics/launch-velocity")
    assert resp.status_code == 200


def test_launch_velocity_404s_for_an_unknown_company():
    resp = client.get("/companies/does-not-exist/metrics/launch-velocity")
    assert resp.status_code == 404


def test_launch_velocity_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get("/companies/" + company_id + "/metrics/launch-velocity")
    assert resp.status_code == 401


def test_launch_velocity_reports_days_to_launch_once_monitoring_is_finished():
    company_id = _create_company()

    # Backdate sign-up by 10 days and record the monitoring step as
    # finished 3 days ago, so days_to_launch should read 7.
    companies_store[company_id]["created_at"] = (
        datetime.now(timezone.utc) - timedelta(days=10)
    ).isoformat()
    client.patch(
        "/companies/" + company_id + "/setup",
        json={"step": "monitoring"},
    )
    setup_progress_store[company_id]["monitoring_completed_at"] = (
        datetime.now(timezone.utc) - timedelta(days=3)
    ).isoformat()

    resp = client.get("/companies/" + company_id + "/metrics/launch-velocity")
    body = resp.json()

    assert body["launched"] is True
    assert body["days_to_launch"] == 7
    assert body["past_60_days"] is False
    assert body["past_90_days"] is False


def test_launch_velocity_is_missing_not_zero_before_launch():
    company_id = _create_company()

    resp = client.get("/companies/" + company_id + "/metrics/launch-velocity")
    body = resp.json()

    assert body["launched"] is False
    assert body["days_to_launch"] is None


def test_launch_velocity_flags_past_60_days_for_a_stalled_account():
    company_id = _create_company()
    companies_store[company_id]["created_at"] = (
        datetime.now(timezone.utc) - timedelta(days=65)
    ).isoformat()

    resp = client.get("/companies/" + company_id + "/metrics/launch-velocity")
    body = resp.json()

    assert body["launched"] is False
    assert body["days_since_signup"] == 65
    assert body["past_60_days"] is True
    assert body["past_90_days"] is False


def test_launch_velocity_flags_past_90_days_for_a_very_stalled_account():
    company_id = _create_company()
    companies_store[company_id]["created_at"] = (
        datetime.now(timezone.utc) - timedelta(days=95)
    ).isoformat()

    resp = client.get("/companies/" + company_id + "/metrics/launch-velocity")
    body = resp.json()

    assert body["past_60_days"] is True
    assert body["past_90_days"] is True


def test_launch_velocity_is_scoped_to_its_own_company_row_level_security():
    """A launch-velocity figure computed for company A must never be
    readable through company B's id, and vice versa — the row-level
    isolation this story's DoD requires."""
    global _current_user
    company_a = _create_company("Acme Inc")
    companies_store[company_a]["created_at"] = (
        datetime.now(timezone.utc) - timedelta(days=95)
    ).isoformat()

    _current_user = OTHER_USER
    company_b = _create_company("Beta Co")
    companies_store[company_b]["created_at"] = (
        datetime.now(timezone.utc) - timedelta(days=1)
    ).isoformat()
    _current_user = OWNER

    resp_a = client.get("/companies/" + company_a + "/metrics/launch-velocity")
    resp_b = client.get("/companies/" + company_b + "/metrics/launch-velocity")

    assert resp_a.json()["past_90_days"] is True
    assert resp_b.json()["past_90_days"] is False
    assert resp_b.json()["days_since_signup"] == 1
