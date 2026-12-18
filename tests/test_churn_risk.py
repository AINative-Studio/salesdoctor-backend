"""SD-31a: As a CS leader, I want a churn risk score from inactivity and
launch status, so that silent accounts show up early even before
support-ticket data is connected.

Acceptance criteria under test:
- Risk combines anonymized account-level inactivity and launch status
  (no individual user data).
- Each flagged account lists its reasons.
- Risk is calculated in code, not by an AI call.

Plus the definition-of-done's row-level security test: one company's
churn-risk score (and the sync/setup data it is built from) must never be
visible through another company's id.

Endpoint: GET /companies/{id}/metrics/churn-risk

Signals used (per docs/gap-analysis.md's SD-31a split — inactivity and
launch status only; support tickets are SD-31b, sprint 3):
- Inactivity: days since this company's most recent connector sync run,
  across any tool (app/stores/sync_runs.py, SD-11/12) — account-level
  connector-operation metadata, never a per-user activity log.
- Launch status: whether this company has finished the final
  "monitoring" step of the guided setup wizard
  (app/stores/setup_progress.py, SD-62/63) — this codebase's own
  definition of "live".
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import SyncRun
from app.main import app
from app.stores.companies import companies_store
from app.stores.setup_progress import setup_progress_store
from app.stores.sync_runs import record_run, sync_runs_store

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
    sync_runs_store.clear()
    setup_progress_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    sync_runs_store.clear()
    setup_progress_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def _record_sync(company_id: str, tool: str, days_ago: int) -> None:
    started = datetime.now(timezone.utc) - timedelta(days=days_ago, minutes=5)
    ended = datetime.now(timezone.utc) - timedelta(days=days_ago)
    record_run(
        company_id,
        SyncRun(tool=tool, started_at=started, ended_at=ended, rows_read=10, error=None),
    )


def _mark_launched(company_id: str) -> None:
    resp = client.patch(f"/companies/{company_id}/setup", json={"step": "monitoring"})
    assert resp.status_code == 200


def test_recently_active_launched_company_has_no_risk_reasons():
    """A company that has synced recently and finished setup (launched)
    should not be flagged for either signal."""
    company_id = _create_company()
    _record_sync(company_id, "hubspot", days_ago=1)
    _mark_launched(company_id)

    resp = client.get(f"/companies/{company_id}/metrics/churn-risk")

    assert resp.status_code == 200
    body = resp.json()
    assert body["reasons"] == []
    assert body["risk_score"] == 0.0


def test_inactive_company_is_flagged_with_a_reason():
    """AC: 'Each flagged account lists its reasons.' A company whose most
    recent sync is far in the past is flagged for inactivity, and the
    response states why."""
    company_id = _create_company()
    _record_sync(company_id, "hubspot", days_ago=45)
    _mark_launched(company_id)

    resp = client.get(f"/companies/{company_id}/metrics/churn-risk")

    body = resp.json()
    assert body["risk_score"] > 0.0
    assert any(reason["signal"] == "inactivity" for reason in body["reasons"])


def test_company_that_has_not_launched_is_flagged_with_a_reason():
    """AC: 'Risk combines ... launch status.' A company that has not
    finished the guided-setup monitoring step is flagged, separate from
    the inactivity signal."""
    company_id = _create_company()
    _record_sync(company_id, "hubspot", days_ago=1)
    # Never marks the monitoring step complete.

    resp = client.get(f"/companies/{company_id}/metrics/churn-risk")

    body = resp.json()
    assert body["risk_score"] > 0.0
    assert any(reason["signal"] == "launch_status" for reason in body["reasons"])


def test_company_with_no_sync_history_shows_inactivity_as_missing_not_zero():
    """code-quality.md: 'A value that couldn't be computed shows as
    missing — never silently as zero.' A company with no recorded sync
    runs at all has no way to compute days-since-last-sync, so that is
    reported as missing data, not as a fabricated zero-risk green light.
    """
    company_id = _create_company()
    _mark_launched(company_id)

    resp = client.get(f"/companies/{company_id}/metrics/churn-risk")

    body = resp.json()
    assert any(
        reason["signal"] == "inactivity" and reason.get("missing") is True
        for reason in body["reasons"]
    )


def test_risk_combines_both_signals_additively():
    """AC: 'Risk combines ... inactivity and launch status.' A company
    flagged on both signals scores higher than one flagged on only one."""
    both_flagged = _create_company("Both flagged")
    _record_sync(both_flagged, "hubspot", days_ago=60)
    # not launched

    one_flagged = _create_company("One flagged")
    _record_sync(one_flagged, "hubspot", days_ago=60)
    _mark_launched(one_flagged)

    resp_both = client.get(f"/companies/{both_flagged}/metrics/churn-risk")
    resp_one = client.get(f"/companies/{one_flagged}/metrics/churn-risk")

    assert resp_both.json()["risk_score"] > resp_one.json()["risk_score"]


def test_churn_risk_is_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's sync history and setup progress must never leak into
    Company B's churn-risk score, and an unknown company id 404s rather
    than returning a guessable default.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    # Company A: long inactive, not launched -> should be flagged on both.
    _record_sync(company_a, "hubspot", days_ago=90)

    # Company B: active and launched -> should be clean.
    _record_sync(company_b, "hubspot", days_ago=1)
    _mark_launched(company_b)

    body_a = client.get(f"/companies/{company_a}/metrics/churn-risk").json()
    body_b = client.get(f"/companies/{company_b}/metrics/churn-risk").json()

    assert body_a["risk_score"] > 0.0
    assert body_b["risk_score"] == 0.0
    assert body_b["reasons"] == []

    resp_wrong_id = client.get(f"/companies/{uuid.uuid4()}/metrics/churn-risk")
    assert resp_wrong_id.status_code == 404
