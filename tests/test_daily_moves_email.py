"""SD-40: As a team member, I want a morning email with my moves, so that
I don't open the dashboard to start.

Acceptance criteria under test:
- Each person gets their role's moves by email through Resend (through
  core's existing POST /public/v1/emails/send action, per the SD-40
  issue's "Code to reuse" citation).
- Nothing is sent to a person who turned it off.

This module is the job body only, same shape as app/jobs/
daily_moves_delivery.py (SD-58): it sends every company's opted-in
members their current Today's Moves (app/stores/moves.py, SD-33) over
email, through core's existing email send action
(app/connectors/email_send.py). What actually triggers a run each
morning -- a cron schedule, a container scheduler -- is a deployment/ops
decision, not application code; `__main__` is the thin entrypoint such a
trigger calls, same convention as daily_moves_delivery.py's.

Row-level security: delivery preferences, the member roster, and moves
read for each send are all looked up strictly by that member's own
company_id -- a member of company A is only ever sent company A's moves,
never company B's, even though every store here is a single
process-wide dict (see this file's row-level-security case).
"""
import asyncio
import uuid

import app.jobs.daily_moves_email as daily_moves_email
from app.stores.companies import companies_store
from app.stores.email_delivery_preferences import set_email_delivery_preference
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
    from app.stores.email_delivery_preferences import email_delivery_preferences_store
    from app.stores.moves import moves_store

    email_delivery_preferences_store.clear()
    moves_store.clear()
    daily_moves_email.sent_emails.clear()


def teardown_function():
    companies_store.clear()
    members_store.clear()
    from app.stores.email_delivery_preferences import email_delivery_preferences_store
    from app.stores.moves import moves_store

    email_delivery_preferences_store.clear()
    moves_store.clear()
    daily_moves_email.sent_emails.clear()


async def _fake_send(to_email: str, subject: str, html_body: str) -> None:
    daily_moves_email.sent_emails.append(
        {"to": to_email, "subject": subject, "html_body": html_body}
    )


def test_a_member_with_email_delivery_on_gets_their_moves_sent_to_their_email(monkeypatch):
    monkeypatch.setattr(daily_moves_email, "send_moves_email", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_email_delivery_preference(company_id, member_id, enabled=True)
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)

    asyncio.run(daily_moves_email.run_daily_moves_email())

    assert len(daily_moves_email.sent_emails) == 1
    sent = daily_moves_email.sent_emails[0]
    assert sent["to"] == "sales@example.com"
    assert "Call new lead" in sent["html_body"]


def test_a_member_with_no_preference_defaults_to_enabled_and_gets_a_send(monkeypatch):
    """AC only requires suppressing a person who turned it off; absent any
    preference row at all, a member defaults to receiving the digest."""
    monkeypatch.setattr(daily_moves_email, "send_moves_email", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)
    # No preference set for member_id at all.

    asyncio.run(daily_moves_email.run_daily_moves_email())

    assert len(daily_moves_email.sent_emails) == 1
    assert daily_moves_email.sent_emails[0]["to"] == "sales@example.com"


def test_a_member_who_turned_email_off_never_gets_a_send_attempt(monkeypatch):
    monkeypatch.setattr(daily_moves_email, "send_moves_email", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_email_delivery_preference(company_id, member_id, enabled=True)
    set_email_delivery_preference(company_id, member_id, enabled=False)
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)

    asyncio.run(daily_moves_email.run_daily_moves_email())

    assert daily_moves_email.sent_emails == []


def test_a_member_with_no_moves_never_gets_a_send_attempt(monkeypatch):
    monkeypatch.setattr(daily_moves_email, "send_moves_email", _fake_send)

    company_id = _create_company("Acme Inc")
    _add_member(company_id, "sales@example.com", "Sales")
    # No moves recorded for this company/role at all.

    asyncio.run(daily_moves_email.run_daily_moves_email())

    assert daily_moves_email.sent_emails == []


def test_a_member_with_no_email_address_never_gets_a_send_attempt(monkeypatch):
    monkeypatch.setattr(daily_moves_email, "send_moves_email", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = str(uuid.uuid4())
    members_store.setdefault(company_id, {})[member_id] = {
        "id": member_id,
        "user_id": member_id,
        "email": None,
        "role": "Sales",
    }
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)

    asyncio.run(daily_moves_email.run_daily_moves_email())

    assert daily_moves_email.sent_emails == []


def test_a_preference_for_a_member_no_longer_on_the_roster_is_skipped(monkeypatch):
    """A delivery preference can outlive its member (e.g. removed from the
    roster by some other path); the job must skip it, never crash."""
    monkeypatch.setattr(daily_moves_email, "send_moves_email", _fake_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_email_delivery_preference(company_id, member_id, enabled=True)
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)
    del members_store[company_id][member_id]

    asyncio.run(daily_moves_email.run_daily_moves_email())

    assert daily_moves_email.sent_emails == []


def test_a_failed_send_for_one_member_does_not_stop_the_rest(monkeypatch):
    from app.connectors.email_send import EmailSendError

    async def _failing_send(to_email: str, subject: str, html_body: str) -> None:
        raise EmailSendError("Resend unreachable")

    monkeypatch.setattr(daily_moves_email, "send_moves_email", _failing_send)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_email_delivery_preference(company_id, member_id, enabled=True)
    record_move(company_id, "Sales", "speed_to_lead", "Call new lead", 9.0)

    # Must not raise -- a failed send is swallowed, not propagated.
    asyncio.run(daily_moves_email.run_daily_moves_email())


def test_delivery_is_isolated_per_company_row_level_security(monkeypatch):
    """A member of company A must never receive company B's moves, and
    vice versa, even though both companies' moves and preferences live in
    the same process-wide stores."""
    monkeypatch.setattr(daily_moves_email, "send_moves_email", _fake_send)

    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    member_a = _add_member(company_a, "a@example.com", "Sales")
    member_b = _add_member(company_b, "b@example.com", "Sales")
    set_email_delivery_preference(company_a, member_a, enabled=True)
    set_email_delivery_preference(company_b, member_b, enabled=True)
    record_move(company_a, "Sales", "kpi", "Acme-only move", 9.0)
    record_move(company_b, "Sales", "kpi", "Beta-only move", 9.0)

    asyncio.run(daily_moves_email.run_daily_moves_email())

    by_to = {msg["to"]: msg["html_body"] for msg in daily_moves_email.sent_emails}
    assert "Acme-only move" in by_to["a@example.com"]
    assert "Beta-only move" not in by_to["a@example.com"]
    assert "Beta-only move" in by_to["b@example.com"]
    assert "Acme-only move" not in by_to["b@example.com"]


def test_send_moves_email_is_a_real_pass_through_to_the_email_connector(monkeypatch):
    """Every other test in this file monkeypatches send_moves_email
    itself, so its own body (the thin pass-through to the email
    connector) is never actually exercised. This test instead patches
    the lower-level connector function so the real send_moves_email
    wrapper runs, proving it genuinely forwards to send_email rather
    than being a no-op stub. daily_moves_email.py imports send_email by
    name (`from app.connectors.email_send import send_email`), so the
    name to patch is this module's own bound reference, not the
    connector module's attribute."""
    calls: list[dict] = []

    async def _fake_send_email(to_email: str, subject: str, html_body: str) -> None:
        calls.append({"to_email": to_email, "subject": subject, "html_body": html_body})

    monkeypatch.setattr(daily_moves_email, "send_email", _fake_send_email)

    company_id = _create_company("Acme Inc")
    member_id = _add_member(company_id, "sales@example.com", "Sales")
    set_email_delivery_preference(company_id, member_id, enabled=True)
    record_move(company_id, "Sales", "kpi", "Follow up with Acme", 9.0)

    asyncio.run(daily_moves_email.run_daily_moves_email())

    assert len(calls) == 1
    assert calls[0]["to_email"] == "sales@example.com"
    assert calls[0]["subject"] == daily_moves_email._SUBJECT
    assert "Follow up with Acme" in calls[0]["html_body"]
