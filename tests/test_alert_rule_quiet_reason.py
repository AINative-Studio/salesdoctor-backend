"""SD-61: As Paul, I want to see why a rule was quieted, so that I trust
the tuning.

Endpoint: GET /companies/{id}/alert-rules/{rule_id}

Acceptance criteria:
- Each quieted rule shows its vote counts and the change made.

Decision made by Toby (the project owner), not Paul -- flagged for
override if wrong:
SD-60's existing GET /companies/{id}/alert-rules list endpoint already
returns each rule's full `quiet_reason` object (vote counts, noise
ratio, thresholds, previous/new cooldown) -- confirmed by reading
app/stores/alert_rules.py and app/routers/alert_rules.py directly
before writing any code here. SD-61 was blocked only on SD-60's "mostly
Noise" threshold definition, which SD-60 has already resolved and
merged (PR #171). There is no second decision left for this story --
it is a straightforward read endpoint over SD-60's existing data, per
the SD-61 issue's own text ("reading directly off SD-60's existing
data... no new decision needed here").

What this story adds on top of SD-60: a single-rule detail endpoint,
GET /companies/{id}/alert-rules/{rule_id}, so a caller can fetch one
specific rule's quiet_reason directly (by rule_id) instead of fetching
every rule for the company and filtering client-side. This is the
natural REST shape for "show me why *this* rule was quieted" (AC uses
singular "a rule"), and matches this repo's existing pattern of a
collection endpoint (SD-60's GET .../alert-rules) plus a single-item
detail endpoint under it (e.g. app/routers/alerts.py's
GET .../alerts/{alert_id} alongside GET .../alerts).

DoD:
- Starts with a failing test: this file's red commit.
- Read-only connectors: N/A -- this endpoint reads this service's own
  alert_rules_store (SD-60); nothing here calls out to an external
  connector.
- No AI arithmetic: this endpoint does zero computation of its own --
  it returns the AlertRule record (including quiet_reason) exactly as
  SD-60's record_rule_vote already computed and stored it.
- Row-level security test passes: a rule can only be read through the
  company_id it actually belongs to (see
  test_quiet_reason_detail_is_scoped_to_its_own_company_row_level_security).
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.alert_rules import (
    DEFAULT_COOLDOWN_MINUTES,
    QUIET_MIN_TOTAL_VOTES,
    QUIET_NOISE_RATIO_THRESHOLD,
    alert_rules_store,
    create_rule,
    record_rule_vote,
)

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


def _override_verified_user():
    return OWNER


def setup_function():
    from app.stores.companies import companies_store

    companies_store.clear()
    alert_rules_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    from app.stores.companies import companies_store

    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    alert_rules_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _quiet_rule(company_id, rule_id, votes=("noise", "noise", "noise", "noise", "noise")):
    for vote in votes:
        record_rule_vote(company_id, rule_id, vote)


def test_get_rule_detail_returns_quiet_reason_once_quieted():
    """AC: 'Each quieted rule shows its vote counts and the change made.'"""
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")
    _quiet_rule(company["id"], rule["id"])

    resp = client.get(f"/companies/{company['id']}/alert-rules/{rule['id']}")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == rule["id"]
    assert body["quieted"] is True
    reason = body["quiet_reason"]
    assert reason["total_votes"] == 5
    assert reason["noise_votes"] == 5
    assert reason["noise_ratio"] == 1.0
    assert reason["min_total_votes_required"] == QUIET_MIN_TOTAL_VOTES
    assert reason["noise_ratio_threshold"] == QUIET_NOISE_RATIO_THRESHOLD
    assert reason["previous_cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES
    assert reason["new_cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES * 2


def test_get_rule_detail_has_null_quiet_reason_when_not_quieted():
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")

    resp = client.get(f"/companies/{company['id']}/alert-rules/{rule['id']}")

    assert resp.status_code == 200
    body = resp.json()
    assert body["quieted"] is False
    assert body["quiet_reason"] is None


def test_get_rule_detail_requires_authentication():
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/alert-rules/{rule['id']}")

    assert resp.status_code == 401


def test_get_rule_detail_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/alert-rules/some-rule-id")

    assert resp.status_code == 404


def test_get_rule_detail_404s_for_unknown_rule_in_a_real_company():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/alert-rules/does-not-exist")

    assert resp.status_code == 404


def test_quiet_reason_detail_is_scoped_to_its_own_company_row_level_security():
    """A rule belonging to company A must never be reachable through
    company B's id, even though both share the same process-wide store
    (same pattern as test_alert_rules.py's row-level-security test)."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    rule = create_rule(company_a["id"], name="Acme-only rule")
    _quiet_rule(company_a["id"], rule["id"])

    resp = client.get(f"/companies/{company_b['id']}/alert-rules/{rule['id']}")

    assert resp.status_code == 404
