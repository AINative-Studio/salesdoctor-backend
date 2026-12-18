"""SD-60: As a founder, I want rules that people keep marking Noise to
fire less, so that alerts stay useful.

Endpoint: GET /companies/{id}/alert-rules

Acceptance criteria:
- A rule with mostly Noise votes fires less for that company.
- The change and its reason are visible.

Decision made by Toby (not Paul), flagged for override if wrong:
A rule qualifies for quieting once it has received at least
QUIET_MIN_TOTAL_VOTES (5) total votes AND at least
QUIET_NOISE_RATIO_THRESHOLD (70%) of those votes are "Noise". Below the
minimum sample size, a rule is never quieted regardless of ratio -- too
little signal to act on. Quieting doubles the rule's cooldown_minutes
(so it fires less often for that company specifically) and records the
vote counts/ratio that triggered it, so the change and its reason stay
visible (AC 2) without guessing at a "mostly Noise" threshold ourselves --
this exact number is Toby's call, not an invented AI arithmetic rule.

"Code to reuse" on the SD-60 issue: "Build new. Vote storage reuses
confirmed-real rlhf.py; no tuning logic exists anywhere." No AlertRule
model/store exists yet in this repo (confirmed by grep across app/) --
SD-36 (Paul's four launch alert rules) is separately blocked on the
content of those four rules, but the quieting mechanism itself does not
need to know what any specific rule watches, only its cooldown and vote
tally. This story ships that mechanism against a minimal company-scoped
AlertRule (id, cooldown_minutes, quieted state) that SD-36 can populate
with real rule content later -- same "ship the mechanism ahead of the
content story" precedent as app/stores/moves.py (SD-33) ahead of SD-36.

DoD:
- Starts with a failing test: this file's red commit.
- Read-only connectors: N/A -- nothing here calls an external connector;
  votes are tallied from this service's own alert_votes record-through
  (SD-38), not re-fetched from the platform feedback service.
- No AI arithmetic: quieting is a plain, deterministic comparison against
  Toby's explicit thresholds (QUIET_MIN_TOTAL_VOTES, QUIET_NOISE_RATIO
  _THRESHOLD) -- no model computes or infers the outcome.
- Row-level security test passes: a rule can only be read or quieted
  through the company_id it actually belongs to (see
  test_quieting_is_scoped_to_its_own_company_row_level_security).
"""
import httpx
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
from app.stores.alert_votes import alert_votes_store
from app.stores.alerts import alerts_store, publish_alert

client = TestClient(app)

INTERACTION_RESPONSE = {
    "interaction_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    "session_id": "sess_123",
    "logged_at": "2026-12-18T00:00:00Z",
}

FEEDBACK_RESPONSE = {
    "feedback_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    "interaction_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    "feedback_type": "thumbs_up",
    "created_at": "2026-12-18T00:00:01Z",
}


def _mock_rlhf(respx_mock):
    respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/proj-1/rlhf/interactions"
    ).mock(return_value=httpx.Response(201, json=INTERACTION_RESPONSE))
    respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/proj-1/rlhf/feedback"
    ).mock(return_value=httpx.Response(201, json=FEEDBACK_RESPONSE))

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
    alerts_store.clear()
    alert_votes_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    from app.stores.companies import companies_store

    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    alert_rules_store.clear()
    alerts_store.clear()
    alert_votes_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_a_new_rule_starts_unquieted_at_the_default_cooldown():
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")

    assert rule["cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES
    assert rule["quieted"] is False


def test_rule_with_mostly_noise_votes_fires_less_once_it_crosses_the_sample_floor():
    """AC: 'A rule with mostly Noise votes fires less for that company.'
    Below QUIET_MIN_TOTAL_VOTES total votes, never quiet regardless of
    ratio -- too little signal (Toby's explicit decision)."""
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")

    # 4 total votes, 100% noise -- still below the 5-vote floor.
    for _ in range(4):
        record_rule_vote(company["id"], rule["id"], "noise")

    rule = alert_rules_store[company["id"]][rule["id"]]
    assert rule["quieted"] is False
    assert rule["cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES

    # 5th vote crosses the floor at exactly 100% >= 70% noise -- quiets now.
    record_rule_vote(company["id"], rule["id"], "noise")

    rule = alert_rules_store[company["id"]][rule["id"]]
    assert rule["quieted"] is True
    assert rule["cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES * 2


def test_rule_below_the_noise_ratio_threshold_never_quiets():
    """5 votes, only 60% noise (3/5) -- below QUIET_NOISE_RATIO_THRESHOLD
    (70%), so this never fires less even with enough samples."""
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")

    for vote in ("noise", "noise", "noise", "useful", "useful"):
        record_rule_vote(company["id"], rule["id"], vote)

    rule = alert_rules_store[company["id"]][rule["id"]]
    assert rule["quieted"] is False
    assert rule["cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES


def test_quieting_records_the_vote_counts_and_ratio_that_triggered_it():
    """AC: 'The change and its reason are visible.'"""
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")

    for vote in ("noise", "noise", "noise", "noise", "useful"):
        record_rule_vote(company["id"], rule["id"], vote)

    rule = alert_rules_store[company["id"]][rule["id"]]
    assert rule["quieted"] is True
    reason = rule["quiet_reason"]
    assert reason["total_votes"] == 5
    assert reason["noise_votes"] == 4
    assert reason["noise_ratio"] == 0.8
    assert reason["min_total_votes_required"] == QUIET_MIN_TOTAL_VOTES
    assert reason["noise_ratio_threshold"] == QUIET_NOISE_RATIO_THRESHOLD
    assert reason["previous_cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES
    assert reason["new_cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES * 2


def test_a_rule_that_stops_being_mostly_noise_is_not_un_quieted_by_a_single_vote():
    """Quieting only ever tightens a cooldown going forward from crossing
    the floor; a single later useful vote lowering the running ratio back
    under threshold does not retroactively undo an already-quieted rule --
    there is no un-quiet mechanism in this story's AC, only quieting."""
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")

    for vote in ("noise", "noise", "noise", "noise", "noise"):
        record_rule_vote(company["id"], rule["id"], vote)
    record_rule_vote(company["id"], rule["id"], "useful")

    rule = alert_rules_store[company["id"]][rule["id"]]
    assert rule["quieted"] is True
    assert rule["cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES * 2


def test_get_alert_rules_lists_rules_for_the_company():
    company = _create_company()
    create_rule(company["id"], name="Deal gone dark")

    resp = client.get(f"/companies/{company['id']}/alert-rules")

    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["name"] == "Deal gone dark"
    assert body[0]["quieted"] is False
    assert body[0]["quiet_reason"] is None


def test_get_alert_rules_shows_the_quiet_reason_once_quieted():
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")
    for vote in ("noise", "noise", "noise", "noise", "noise"):
        record_rule_vote(company["id"], rule["id"], vote)

    resp = client.get(f"/companies/{company['id']}/alert-rules")

    body = resp.json()
    assert body[0]["quieted"] is True
    assert body[0]["quiet_reason"]["total_votes"] == 5
    assert body[0]["quiet_reason"]["noise_votes"] == 5


def test_get_alert_rules_requires_authentication():
    company = _create_company()
    create_rule(company["id"], name="Deal gone dark")
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/alert-rules")

    assert resp.status_code == 401


def test_get_alert_rules_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/alert-rules")

    assert resp.status_code == 404


def test_quieting_is_scoped_to_its_own_company_row_level_security():
    """A rule belonging to company A must never be reachable, voted on,
    or quieted through company B's id, even though both share the same
    process-wide store (same pattern as test_alerts.py's and
    test_alert_vote.py's row-level-security tests)."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    rule = create_rule(company_a["id"], name="Acme-only rule")

    resp = client.get(f"/companies/{company_b['id']}/alert-rules")
    assert resp.status_code == 200
    assert resp.json() == []

    for vote in ("noise", "noise", "noise", "noise", "noise"):
        record_rule_vote(company_b["id"], rule["id"], vote)

    # The vote call on company B's id for company A's rule_id must be a
    # strict no-op -- it must never reach, let alone quiet, company A's
    # actual rule.
    untouched = alert_rules_store[company_a["id"]][rule["id"]]
    assert untouched["quieted"] is False
    assert untouched["cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES


def test_voting_noise_on_an_alerts_rule_through_the_real_vote_endpoint_can_quiet_it(
    respx_mock,
):
    """End-to-end: SD-38's existing PUT .../alerts/{id}/vote endpoint is
    how a real vote reaches a rule -- not a direct call into this
    story's store. Demonstrates the rule firing less (doubled cooldown)
    purely from voting through the public API, the same path a real user
    takes."""
    _mock_rlhf(respx_mock)
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")

    for _ in range(5):
        alert = publish_alert(
            company["id"], "Deal gone dark", severity="warning", rule_id=rule["id"]
        )
        resp = client.put(
            f"/companies/{company['id']}/alerts/{alert.id}/vote",
            json={"vote": "noise"},
        )
        assert resp.status_code == 200

    rule = alert_rules_store[company["id"]][rule["id"]]
    assert rule["quieted"] is True
    assert rule["cooldown_minutes"] == DEFAULT_COOLDOWN_MINUTES * 2
    assert rule["quiet_reason"]["total_votes"] == 5


def test_voting_on_an_alert_with_no_rule_id_never_touches_any_rule(respx_mock):
    """An alert published without a rule_id (e.g. ad hoc/manual) must not
    be able to affect any rule's tally -- there is nothing to attribute
    the vote to."""
    _mock_rlhf(respx_mock)
    company = _create_company()
    rule = create_rule(company["id"], name="Deal gone dark")
    alert = publish_alert(company["id"], "Ad hoc alert", severity="info")

    resp = client.put(
        f"/companies/{company['id']}/alerts/{alert.id}/vote",
        json={"vote": "noise"},
    )

    assert resp.status_code == 200
    untouched = alert_rules_store[company["id"]][rule["id"]]
    assert untouched["useful_votes"] == 0
    assert untouched["noise_votes"] == 0
