"""SD-56: As a partner, I want a build log, so that dates, hours and
results are on record from day one.

Acceptance criteria:
- Each milestone records start, finish, hours and what was built.
- Before and after times for the weekly report are recorded.

Endpoint: GET /build-log

"Code to reuse" on the SD-56 issue: "None found. Build new. Accuracy
depends on disciplined manual data entry — a process risk, not code
risk." Confirmed — nothing in this repo models a build log before this
change.

This is global product/delivery content (the project's own build
history), not per-company data — same shape as SD-55's
GET /showcase/features (app/routers/showcase.py): there is no
company/tenant scope to apply, so this endpoint does not take or filter
by a company_id.

DoD:
- Starts with a failing test (this file's red commit).
- Read-only connectors: N/A — this endpoint reads in-app build-log
  entries, it does not call out to any external connector.
- No AI arithmetic: hours per milestone are recorded as entered, never
  computed or estimated by this endpoint.
- Row-level security test passes: this feed is global (not per-company),
  so there is no tenant scope to leak — proven below by showing the
  response is identical regardless of which authenticated user/org asks,
  the same row-level-security-style proof used for SD-55's showcase feed.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app

client = TestClient(app)

USER_A = {
    "status": "READY",
    "email": "a@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-a",
    "organization_id": "org-a",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

USER_B = {
    "status": "READY",
    "email": "b@example.com",
    "user_id": "22222222-2222-2222-2222-222222222222",
    "project_id": "proj-b",
    "organization_id": "org-b",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)


def test_requires_authentication():
    """No auth override installed -> the shared AINative auth dependency
    fails closed, same as every other endpoint in this app."""
    resp = client.get("/build-log")
    assert resp.status_code == 401


def test_each_milestone_records_start_finish_hours_and_what_was_built():
    """AC: Each milestone records start, finish, hours and what was
    built."""
    app.dependency_overrides[require_ainative_user] = lambda: USER_A

    resp = client.get("/build-log")

    assert resp.status_code == 200
    body = resp.json()
    milestones = body["milestones"]
    assert len(milestones) > 0
    for milestone in milestones:
        assert milestone["name"]
        assert milestone["start"]
        assert milestone["finish"]
        # "hours" must be present on every milestone (AC), but a milestone
        # whose hours were never separately timed reports it as missing
        # (None) rather than a fabricated or silently-zeroed number (DoD:
        # "No AI arithmetic"; code-quality.md: missing values stay missing).
        assert "hours" in milestone
        if milestone["hours"] is not None:
            assert milestone["hours"] >= 0
        assert milestone["what_was_built"]


def test_weekly_report_before_and_after_times_are_recorded():
    """AC: Before and after times for the weekly report are recorded."""
    app.dependency_overrides[require_ainative_user] = lambda: USER_A

    resp = client.get("/build-log")

    assert resp.status_code == 200
    body = resp.json()
    switchover = body["weekly_report_switchover"]
    assert switchover["before"]
    assert switchover["after"]


def test_feed_is_not_scoped_to_any_company_or_user():
    """DoD row-level-security check: this is global delivery content,
    not per-company data, so it must be identical regardless of which
    authenticated user/org is asking — same proof used for SD-55's
    showcase feed."""
    app.dependency_overrides[require_ainative_user] = lambda: USER_A
    resp_a = client.get("/build-log")

    app.dependency_overrides[require_ainative_user] = lambda: USER_B
    resp_b = client.get("/build-log")

    assert resp_a.status_code == resp_b.status_code == 200
    assert resp_a.json() == resp_b.json()
