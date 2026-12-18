"""SD-58: As a user, I want my daily moves as a Slack direct message, so
that I don't open the dashboard.

Endpoint: PUT /companies/{id}/members/{member_id}/delivery

Acceptance criteria:
- Each person gets their moves in Slack at the set time (covered by the
  delivery job in app/jobs/daily_moves_delivery.py and
  tests/test_daily_moves_delivery.py — this file covers the preference
  endpoint itself).
- A person can turn it off: PUT with enabled=False disables delivery, and
  the delivery job skips any member whose preference is off or unset.

Row-level security: a delivery preference set for a member of company A
must never be readable or writable through company B's id, even when
both members happen to share the same member_id (both companies default
their first member's id to a fresh uuid4, so collisions are not expected
in practice, but the store itself must still only ever look inside its
own company_id bucket).
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.delivery_preferences import delivery_preferences_store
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


def setup_function():
    companies_store.clear()
    members_store.clear()
    delivery_preferences_store.clear()
    app.dependency_overrides[require_ainative_user] = lambda: OWNER


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    delivery_preferences_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _owner_member_id(company: dict) -> str:
    members = client.get(f"/companies/{company['id']}/members").json()["members"]
    return members[0]["id"]


def test_a_member_can_turn_slack_delivery_on_with_a_channel_and_time():
    company = _create_company()
    member_id = _owner_member_id(company)

    resp = client.put(
        f"/companies/{company['id']}/members/{member_id}/delivery",
        json={"enabled": True, "slack_channel": "D0123456", "delivery_time": "08:30"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is True
    assert body["slack_channel"] == "D0123456"
    assert body["delivery_time"] == "08:30:00"


def test_a_member_can_turn_slack_delivery_off():
    company = _create_company()
    member_id = _owner_member_id(company)

    client.put(
        f"/companies/{company['id']}/members/{member_id}/delivery",
        json={"enabled": True, "slack_channel": "D0123456"},
    )

    resp = client.put(
        f"/companies/{company['id']}/members/{member_id}/delivery",
        json={"enabled": False},
    )

    assert resp.status_code == 200
    assert resp.json()["enabled"] is False


def test_setting_delivery_requires_authentication():
    company = _create_company()
    member_id = _owner_member_id(company)
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.put(
        f"/companies/{company['id']}/members/{member_id}/delivery",
        json={"enabled": True},
    )

    assert resp.status_code == 401


def test_setting_delivery_404s_for_unknown_company():
    resp = client.put(
        "/companies/does-not-exist/members/some-member/delivery",
        json={"enabled": True},
    )

    assert resp.status_code == 404


def test_setting_delivery_404s_for_unknown_member():
    company = _create_company()

    resp = client.put(
        f"/companies/{company['id']}/members/does-not-exist/delivery",
        json={"enabled": True},
    )

    assert resp.status_code == 404


def test_delivery_preference_is_scoped_to_its_own_company_row_level_security():
    """Row-level security: a delivery preference set under company A's
    member must never be visible or editable through company B's id, even
    when both stores live in the same process-wide dict."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    member_a = _owner_member_id(company_a)

    client.put(
        f"/companies/{company_a['id']}/members/{member_a}/delivery",
        json={"enabled": True, "slack_channel": "D-acme-only"},
    )

    # The same member_id string is not a member of company B, so setting
    # delivery for it through company B's id must 404, never silently
    # write into (or read from) company A's bucket.
    resp = client.put(
        f"/companies/{company_b['id']}/members/{member_a}/delivery",
        json={"enabled": True, "slack_channel": "D-leaked"},
    )
    assert resp.status_code == 404

    # Company A's own preference is untouched by the attempt above.
    pref = delivery_preferences_store[company_a["id"]][member_a]
    assert pref.slack_channel == "D-acme-only"
    # Company B's bucket was never populated by the cross-company attempt.
    assert member_a not in delivery_preferences_store.get(company_b["id"], {})
