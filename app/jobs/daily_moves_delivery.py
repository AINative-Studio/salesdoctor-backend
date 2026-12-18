"""SD-58: As a user, I want my daily moves as a Slack direct message, so
that I don't open the dashboard.

AC: "Each person gets their moves in Slack at the set time." / "A person
can turn it off."

This module is the job body only, same shape and same scope note as
app/jobs/daily_sync.py (SD-18): it sends every company's enabled members
their current Today's Moves (app/stores/moves.py, SD-33) over Slack,
through core's existing slack/send action
(app/connectors/slack_send.py). What actually triggers a run at each
member's own chosen delivery_time -- a per-member cron schedule, a
container scheduler fanning out by time-of-day -- is a deployment/ops
decision, not application code; `__main__` below is the thin entrypoint
such a trigger calls, same convention as daily_sync.py's.

AC: "A person can turn it off." A member with no delivery preference row
at all, or one explicitly set to enabled=False
(app/stores/delivery_preferences.py), is skipped by construction --
enabled_preferences_for_company() never returns them, so send_slack_message
is never called on their behalf.

Row-level security: the delivery preferences, member roster, and moves
read for each send are all looked up strictly by that member's own
company_id -- a member of company A is only ever sent company A's moves,
never company B's, even though every store here is a single
process-wide dict (see tests/test_daily_moves_delivery.py's
row-level-security case).
"""
from __future__ import annotations

import asyncio

from app.connectors.slack_send import SlackSendError, send_slack_message
from app.stores.companies import companies_store
from app.stores.delivery_preferences import enabled_preferences_for_company
from app.stores.members import members_store
from app.stores.moves import moves_for_role

# Tests patch this module's `send_slack_message` name (monkeypatch) and
# record what would have been sent on their own fake -- this module has
# no side-effecting store of its own beyond the real Slack call.
sent_messages: list[dict] = []


def _format_moves_message(moves: list) -> str:
    # Callers only ever pass a non-empty list (see _deliver_to_member's own
    # early return for an empty one), so this always has at least one line.
    lines = [f"- {move.title}" for move in moves]
    return "Your moves today:\n" + "\n".join(lines)


async def _deliver_to_member(company_id: str, preference) -> None:
    if not preference.slack_channel:
        return
    member = members_store.get(company_id, {}).get(preference.member_id)
    if member is None:
        # The member this preference was set for no longer exists on this
        # company's roster -- nothing to deliver, never a crash.
        return
    moves = moves_for_role(company_id, member["role"], limit=5)
    if not moves:
        return
    message = _format_moves_message(moves)
    try:
        await send_slack_message(preference.slack_channel, message)
    except SlackSendError:
        # A single member's failed send must never stop the rest of the
        # company's (or another company's) deliveries from going out.
        return


async def run_daily_moves_delivery() -> None:
    """Send every company's enabled members their current moves over
    Slack. A member with delivery off, no channel configured, or no
    moves at all is skipped -- never an error, just nothing sent."""
    for company_id in list(companies_store.keys()):
        for preference in enabled_preferences_for_company(company_id):
            await _deliver_to_member(company_id, preference)


if __name__ == "__main__":  # pragma: no cover - thin cron/scheduler entrypoint
    asyncio.run(run_daily_moves_delivery())
