"""SD-35: As a CS leader, I want an Account Health watch list, so that I
prepare for calls.

Acceptance criteria under test:
- Each flagged account shows why it is at risk, key contacts, launch
  milestones and one next action.
- A flagged account always has a reason from real data.

Endpoints:
- GET /companies/{id}/accounts
- GET /companies/{id}/accounts/{account_id}

This combines three already-shipped signals rather than computing anything
new (DoD: "No AI arithmetic" — every figure here is a pure read/compose of
data another story already produced in code):
- Risk reasons: app.metrics.churn_risk.calculate_churn_risk (SD-31a) —
  inactivity (app/stores/sync_runs.py) and launch status
  (app/stores/setup_progress.py).
- Key contacts: app/stores/members.py (SD-05) — this company's own roster.
- Launch milestones: app/stores/setup_progress.py's fixed STEP_ORDER
  (SD-62/63), each with its own completion state, same list
  GET /companies/{id}/setup/wizard already reads (SD-62a).
- Next action: a deterministic, non-AI lookup keyed by which risk
  signal(s) are present (DoD: "No AI arithmetic") — never a model call,
  never free text a human has to have supplied, since none exists for
  this story.

In this codebase a "company" already *is* the account being watched (same
single-tenant-per-company shape as app/routers/moves.py and
app/routers/alerts.py) — there is no separate accounts table. So "the
account health list" for a company is that company's own watch entry,
present only when it is actually flagged (AC: "A flagged account always
has a reason from real data" — an unflagged company has no reason to
watch, so it is absent from the list, not present with an empty reason
list). The detail endpoint reads the same entry directly by its
deterministic id, available even to look up a currently-healthy account a
CS leader already knows about.

Row-level security: one company's account-health entry (and the risk
data, contacts and milestones it is built from) must never be visible
through another company's id.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import SyncRun
from app.main import app
from app.stores.companies import companies_store
from app.stores.members import members_store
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

_current_user = VERIFIED_USER


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = VERIFIED_USER
    companies_store.clear()
    members_store.clear()
    sync_runs_store.clear()
    setup_progress_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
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


def test_healthy_launched_active_company_has_an_empty_watch_list():
    """A company with no risk reasons has nothing to watch — AC: 'A
    flagged account always has a reason from real data' means the inverse
    holds too: no reason, no entry."""
    company_id = _create_company()
    _record_sync(company_id, "hubspot", days_ago=1)
    _mark_launched(company_id)

    resp = client.get(f"/companies/{company_id}/accounts")

    assert resp.status_code == 200
    assert resp.json()["accounts"] == []


def test_inactive_company_appears_on_the_watch_list_with_reasons_and_next_action():
    company_id = _create_company("Acme Inc")
    _record_sync(company_id, "hubspot", days_ago=45)
    _mark_launched(company_id)

    resp = client.get(f"/companies/{company_id}/accounts")

    assert resp.status_code == 200
    accounts = resp.json()["accounts"]
    assert len(accounts) == 1

    account = accounts[0]
    assert account["company_id"] == company_id
    assert account["company_name"] == "Acme Inc"
    assert account["risk_score"] > 0.0
    assert any(r["signal"] == "inactivity" for r in account["reasons"])
    assert account["next_action"]
    assert isinstance(account["next_action"], str) and len(account["next_action"]) > 0


def test_watch_list_entry_includes_key_contacts():
    """AC: 'Each flagged account shows ... key contacts.' Contacts are this
    company's own member roster (SD-05)."""
    company_id = _create_company()
    _record_sync(company_id, "hubspot", days_ago=60)

    invite_resp = client.post(
        f"/companies/{company_id}/members",
        json={"email": "cs-contact@acme.com", "role": "Implementation and CS"},
    )
    assert invite_resp.status_code == 201

    resp = client.get(f"/companies/{company_id}/accounts")
    account = resp.json()["accounts"][0]

    emails = [c["email"] for c in account["contacts"]]
    assert "cs-contact@acme.com" in emails
    # The company owner is auto-added as a member on creation (SD-05).
    assert "owner@example.com" in emails


def test_watch_list_entry_includes_launch_milestones():
    """AC: 'Each flagged account shows ... launch milestones.' Milestones
    are the same fixed setup-wizard steps SD-62a already exposes, each
    with this company's own completion state."""
    company_id = _create_company()
    _record_sync(company_id, "hubspot", days_ago=60)
    client.patch(f"/companies/{company_id}/setup", json={"step": "connect_tools"})

    resp = client.get(f"/companies/{company_id}/accounts")
    account = resp.json()["accounts"][0]

    milestones = {m["step"]: m["completed"] for m in account["launch_milestones"]}
    assert milestones["connect_tools"] is True
    assert milestones["monitoring"] is False
    assert len(account["launch_milestones"]) == 5


def test_next_action_differs_by_which_signal_is_flagged():
    """DoD: 'No AI arithmetic' — next_action is a deterministic lookup
    keyed by which reasons are present, not free text, so an
    inactivity-only account and a launch-status-only account get
    different, stable next actions."""
    inactive_only = _create_company("Inactive Only")
    _record_sync(inactive_only, "hubspot", days_ago=60)
    _mark_launched(inactive_only)

    not_launched_only = _create_company("Not Launched Only")
    _record_sync(not_launched_only, "hubspot", days_ago=1)
    # never launched

    action_inactive = client.get(
        f"/companies/{inactive_only}/accounts"
    ).json()["accounts"][0]["next_action"]
    action_not_launched = client.get(
        f"/companies/{not_launched_only}/accounts"
    ).json()["accounts"][0]["next_action"]

    assert action_inactive != action_not_launched


def test_get_one_account_by_id_returns_its_detail():
    company_id = _create_company("Acme Inc")
    _record_sync(company_id, "hubspot", days_ago=45)

    list_resp = client.get(f"/companies/{company_id}/accounts")
    account_id = list_resp.json()["accounts"][0]["account_id"]

    detail_resp = client.get(f"/companies/{company_id}/accounts/{account_id}")

    assert detail_resp.status_code == 200
    body = detail_resp.json()
    assert body["account_id"] == account_id
    assert body["company_id"] == company_id
    assert body["next_action"]


def test_get_one_account_works_even_when_currently_healthy():
    """A CS leader can look up an account they already know about even
    once it's no longer flagged — the detail endpoint doesn't require the
    account to currently be on the watch list."""
    company_id = _create_company("Acme Inc")
    _record_sync(company_id, "hubspot", days_ago=1)
    _mark_launched(company_id)

    detail_resp = client.get(f"/companies/{company_id}/accounts/{company_id}")

    assert detail_resp.status_code == 200
    assert detail_resp.json()["reasons"] == []
    assert detail_resp.json()["risk_score"] == 0.0


def test_unknown_account_id_404s():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/accounts/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_accounts_list_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/accounts")
    assert resp.status_code == 401


def test_accounts_404s_for_an_unknown_company():
    resp = client.get("/companies/does-not-exist/accounts")
    assert resp.status_code == 404


def test_account_health_is_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes. Company A's risk reasons,
    contacts and milestones must never surface through Company B's id,
    and an unknown company id 404s rather than returning a guessable
    default."""
    global _current_user

    company_a = _create_company("Company A")
    _record_sync(company_a, "hubspot", days_ago=90)
    client.post(
        f"/companies/{company_a}/members",
        json={"email": "contact-a@acme.com", "role": "Sales"},
    )

    _current_user = OTHER_USER
    company_b = _create_company("Company B")
    _record_sync(company_b, "hubspot", days_ago=1)
    _mark_launched(company_b)
    _current_user = VERIFIED_USER

    accounts_a = client.get(f"/companies/{company_a}/accounts").json()["accounts"]
    accounts_b = client.get(f"/companies/{company_b}/accounts").json()["accounts"]

    assert len(accounts_a) == 1
    assert accounts_a[0]["company_id"] == company_a
    contact_emails_a = [c["email"] for c in accounts_a[0]["contacts"]]
    assert "contact-a@acme.com" in contact_emails_a
    assert "contact-a@acme.com" not in [
        c["email"] for acc in accounts_b for c in acc["contacts"]
    ]
    assert accounts_b == []

    resp_wrong_id = client.get(f"/companies/{uuid.uuid4()}/accounts")
    assert resp_wrong_id.status_code == 404


def test_is_flagged_is_true_when_churn_risk_has_at_least_one_reason():
    """Direct unit coverage of the exported `is_flagged` helper. AC: 'A
    flagged account always has a reason from real data' -- read the
    other direction, any churn risk carrying a real reason is flagged."""
    from app.metrics.account_health import is_flagged
    from app.metrics.churn_risk import ChurnRisk, RiskReason

    risky = ChurnRisk(
        risk_score=0.6,
        reasons=[RiskReason(signal="inactivity", detail="No sync in 30 days", weight=0.6)],
    )
    healthy = ChurnRisk(risk_score=0.0, reasons=[])

    assert is_flagged(risky) is True
    assert is_flagged(healthy) is False
