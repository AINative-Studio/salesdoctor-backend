"""SD-40: As a team member, I want a morning email with my moves, so
that I don't open the dashboard to start.

AC: "Each person gets their role's moves by email through Resend." /
"Nothing is sent to a person who turned it off."

This module is the job body only, same shape and same scope note as
app/jobs/daily_moves_delivery.py (SD-58): it sends every company's
opted-in members their current Today's Moves (app/stores/moves.py,
SD-33) by email, through core's existing emails/send endpoint
(app/connectors/email_send.py). What actually triggers a run each
morning -- a per-member cron schedule, a container scheduler fanning out
by time-of-day -- is a deployment/ops decision, not application code;
`__main__` below is the thin entrypoint such a trigger calls, same
convention as daily_moves_delivery.py's.

AC: "Nothing is sent to a person who turned it off." A member explicitly
opted out (app/stores/email_delivery_preferences.py, enabled=False) is
skipped by construction -- is_email_delivery_enabled() returns False for
them and send_moves_email is never called on their behalf. A member with
no preference row at all defaults to enabled (see that store's
docstring), since the acceptance criteria only requires suppressing an
explicit opt-out.

Row-level security: the delivery preferences, member roster, and moves
read for each send are all looked up strictly by that member's own
company_id -- a member of company A is only ever sent company A's moves,
never company B's, even though every store here is a single
process-wide dict (see tests/test_daily_moves_email.py's
row-level-security case).
"""
from __future__ import annotations

import asyncio
import html

from app.connectors.email_send import EmailSendError, send_email
from app.stores.companies import companies_store
from app.stores.email_delivery_preferences import is_email_delivery_enabled
from app.stores.members import members_store
from app.stores.moves import moves_for_role

# Tests patch this module's `send_moves_email` name (monkeypatch) and
# record what would have been sent on their own fake -- this module has
# no side-effecting store of its own beyond the real email call.
sent_emails: list[dict] = []

_SUBJECT = "Your moves today"


def _render_digest_html(moves: list) -> str:
    # Callers only ever pass a non-empty list (see _deliver_to_member's own
    # early return for an empty one), so this always has at least one line.
    items = "".join(f"<li>{html.escape(move.title)}</li>" for move in moves)
    return (
        "<html><body>"
        "<h1>Your moves today</h1>"
        f"<ul>{items}</ul>"
        "</body></html>"
    )


async def send_moves_email(to_email: str, subject: str, html_body: str) -> None:
    """Thin pass-through to the email connector, kept as its own
    module-level function so tests can monkeypatch this module's
    attribute directly (same pattern as daily_moves_delivery.py's
    `send_slack_message` re-export)."""
    await send_email(to_email, subject, html_body)


async def _deliver_to_member(company_id: str, member_id: str, member: dict) -> None:
    if not is_email_delivery_enabled(company_id, member_id):
        return
    email = member.get("email")
    if not email:
        return
    moves = moves_for_role(company_id, member["role"], limit=5)
    if not moves:
        return
    html_body = _render_digest_html(moves)
    try:
        await send_moves_email(email, _SUBJECT, html_body)
    except EmailSendError:
        # A single member's failed send must never stop the rest of the
        # company's (or another company's) deliveries from going out.
        return


async def run_daily_moves_email() -> None:
    """Send every company's opted-in members their current moves by
    email. A member who turned delivery off, has no email address, or
    has no moves at all is skipped -- never an error, just nothing
    sent."""
    for company_id in list(companies_store.keys()):
        for member_id, member in list(members_store.get(company_id, {}).items()):
            await _deliver_to_member(company_id, member_id, member)


if __name__ == "__main__":  # pragma: no cover - thin cron/scheduler entrypoint
    asyncio.run(run_daily_moves_email())
