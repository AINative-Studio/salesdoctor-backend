"""SD-58: As a user, I want my daily moves as a Slack direct message, so
that I don't open the dashboard.

Acceptance criteria under test:
- Each person with delivery turned on gets their moves sent to Slack
  (through core's existing POST /api/v1/public/memory/v2/actions/
  slack/send action, per the SD-58 issue's "Code to reuse" citation).
- A person can turn it off: a member with no preference, or an explicitly
  disabled one, never gets a send attempt.

This module is the job body only, same shape and same scope note as
app/jobs/daily_sync.py (SD-18): what actually triggers it once a day at
each member's chosen delivery_time is a deployment/ops concern (cron, a
container scheduler) outside this app's code.

Row-level security: each company's own moves and delivery preferences are
read strictly through its own company_id — a send for company A's member
never reads company B's moves, even though both stores are process-wide
dicts in this in-memory scope.
"""
import asyncio
import uuid

import app.jobs.daily_moves_delivery as daily_moves_delivery
from app.stores.companies import companies_store
from app.stores.delivery_preferences import set_delivery_preference
from app.stores.members import members_store
from app.stores.moves import record_move


def _create_company(name: str) -> str:
    company_id = str(uuid.uuid4())
    companies_store[company_id] = {
        "id": company_id,
        "name": name,
        "owner_user_id": "11111111-1111-1111-1111-111111111111",
        "owner_email": "owner@example.com",
    }
    return company_id


def _add_member(company_id: str, email: str, role: str) -> str:
    member_id = str(uuid.uuid4())
    members_store.setdefault(company_id, {})[member_id] = {
        "id": member_id,
        "user_id": member_id,
        "email": email,
        "role": role,
    }
    return member_id


def setup_function():
    companies_store.clear()
    members_store.clear()
    from app.stores.delivery_preferences import delivery_preferences_store
    from app.stores.moves import moves_store

    delivery_preferences_store.clear()
    moves_store.clear()
    daily_moves_delivery.sent_messages.clear()


def teardown_function():
    companies_store.clear()
    members_store.clear()
    from app.stores.delivery_preferences import delivery_preferences_store
    from app.stores.moves import moves_store

    delivery_preferences_store.clear()
    moves_store.clear()
    daily_moves_delivery.sent_messages.clear()


async def _fake_send(channel: str, message: str) -> None:
    daily_moves_delivery.sent_messages.append({"channel": channel, "message": message})


def test_a_member_with_delivery_on_gets_their_moves_sent_to_their_channel(monkeypatch):
    monkeypatch.setattr(daily_moves_delivery, "send_slack_message", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_delivery_preference(company_id, member_id, enabled=True, slack_channel="D-sales")
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)

    asyncio.run(daily_moves_delivery.run_daily_moves_delivery())

    assert len(daily_moves_delivery.sent_messages) == 1
    sent = daily_moves_delivery.sent_messages[0]
    assert sent["channel"] == "D-sales"
    assert "Call new lead" in sent["message"]


def test_a_member_with_no_preference_never_gets_a_send_attempt(monkeypatch):
    monkeypatch.setattr(daily_moves_delivery, "send_slack_message", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)
    # No delivery preference set for member_id at all.

    asyncio.run(daily_moves_delivery.run_daily_moves_delivery())

    assert daily_moves_delivery.sent_messages == []


def test_a_member_who_turned_delivery_off_never_gets_a_send_attempt(monkeypatch):
    monkeypatch.setattr(daily_moves_delivery, "send_slack_message", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_delivery_preference(company_id, member_id, enabled=True, slack_channel="D-sales")
    set_delivery_preference(company_id, member_id, enabled=False, slack_channel="D-sales")
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)

    asyncio.run(daily_moves_delivery.run_daily_moves_delivery())

    assert daily_moves_delivery.sent_messages == []


def test_a_member_with_no_moves_never_gets_a_send_attempt(monkeypatch):
    monkeypatch.setattr(daily_moves_delivery, "send_slack_message", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_delivery_preference(company_id, member_id, enabled=True, slack_channel="D-sales")
    # No moves recorded for this company/role at all.

    asyncio.run(daily_moves_delivery.run_daily_moves_delivery())

    assert daily_moves_delivery.sent_messages == []


def test_a_preference_with_no_slack_channel_never_gets_a_send_attempt(monkeypatch):
    monkeypatch.setattr(daily_moves_delivery, "send_slack_message", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_delivery_preference(company_id, member_id, enabled=True, slack_channel=None)
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)

    asyncio.run(daily_moves_delivery.run_daily_moves_delivery())

    assert daily_moves_delivery.sent_messages == []


def test_a_preference_for_a_member_no_longer_on_the_roster_is_skipped(monkeypatch):
    """A delivery preference can outlive its member (e.g. removed from the
    roster by some other path); the job must skip it, never crash."""
    monkeypatch.setattr(daily_moves_delivery, "send_slack_message", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_delivery_preference(company_id, member_id, enabled=True, slack_channel="D-sales")
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)
    del members_store[company_id][member_id]

    asyncio.run(daily_moves_delivery.run_daily_moves_delivery())

    assert daily_moves_delivery.sent_messages == []


def test_a_failed_send_for_one_member_does_not_stop_the_rest(monkeypatch):
    from app.connectors.slack_send import SlackSendError

    async def _failing_send(channel: str, message: str) -> None:
        raise SlackSendError("Slack unreachable")

    monkeypatch.setattr(daily_moves_delivery, "send_slack_message", _failing_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_delivery_preference(company_id, member_id, enabled=True, slack_channel="D-sales")
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)

    # Must not raise -- a failed send is swallowed, not propagated.
    asyncio.run(daily_moves_delivery.run_daily_moves_delivery())


def test_delivery_is_isolated_per_company_row_level_security(monkeypatch):
    """A member of company A must never receive company B's moves, and
    vice versa, even though both companies' moves and preferences live in
    the same process-wide stores."""
    monkeypatch.setattr(daily_moves_delivery, "send_slack_message", _fake_send)

    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    member_a = _add_member(company_a, "a@example.com", "Sales")
    member_b = _add_member(company_b, "b@example.com", "Sales")
    set_delivery_preference(company_a, member_a, enabled=True, slack_channel="D-a")
    set_delivery_preference(company_b, member_b, enabled=True, slack_channel="D-b")
    record_move(company_a, "Sales", "kpi", "Acme-only move", 9.0)
    record_move(company_b, "Sales", "kpi", "Beta-only move", 9.0)

    asyncio.run(daily_moves_delivery.run_daily_moves_delivery())

    by_channel = {msg["channel"]: msg["message"] for msg in daily_moves_delivery.sent_messages}
    assert "Acme-only move" in by_channel["D-a"]
    assert "Beta-only move" not in by_channel["D-a"]
    assert "Beta-only move" in by_channel["D-b"]
    assert "Acme-only move" not in by_channel["D-b"]
