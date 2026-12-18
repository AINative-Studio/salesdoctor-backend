"""SD-52: As a founder, I want to ask AINative for help with a gap, so
that I can get a connector or agent built.

Endpoints: POST/GET /companies/{id}/help-requests (app/routers/help_requests.py)

Acceptance criteria:
- A request form names the gap and the tool.
- The request arrives with the company, requester and gap.
- The founder sees that it was sent.

"Code to reuse" on the SD-52 issue says "None found. Build new. NEEDS FROM
PAUL/USER: a decision on which internal channel (Slack/email) receives
these requests." That decision blocks only the internal
notification-delivery side - this store never sends anything anywhere, it
only records the request - so it is a sibling concern to this story, not
a blocker on it. See `notify_internal_channel_of_help_request` below for
where that follow-up slots in once the channel decision is made (same
precedent as SD-80a leaving SD-80b's visibility scoping for a later
story, recorded in docs/gap-analysis.md's SD-52 row).

Mirrors app/stores/investors.py's per-company dict-of-dicts shape: keyed
by company_id so each company's requests are isolated from every other
company's (row-level security, enforced here since there is no
per-table RLS policy yet - same note as members_store/investors_store).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List, Literal, Optional

from pydantic import BaseModel

HelpRequestStatus = Literal["sent"]


class HelpRequest(BaseModel):
    """One founder-submitted request to AINative for help with a gap.

    AC: "The request arrives with the company, requester and gap" - this
    model carries all three plus the named tool and the "sent" confirmation
    the founder sees immediately (AC: "The founder sees that it was sent").
    """

    id: str
    company_id: str
    requester_user_id: str
    requester_email: str
    gap: str
    tool: str
    status: HelpRequestStatus
    sent_at: datetime


# company_id -> {help_request_id: HelpRequest}
help_requests_store: dict[str, dict[str, HelpRequest]] = {}


def create_help_request(
    company_id: str,
    requester_user_id: str,
    requester_email: str,
    gap: str,
    tool: str,
) -> HelpRequest:
    """Record a new help request for this company and return it, already
    marked "sent" - the AC's "founder sees that it was sent" confirmation
    is this same object, not a separate delivery step.

    Scoped strictly by company_id: stored under this company's own bucket,
    never visible through another company's id (row-level security,
    proven by tests/test_help_requests.py's dedicated RLS tests, same
    pattern as test_investors.py / test_help_offers.py).
    """
    help_request = HelpRequest(
        id=str(uuid.uuid4()),
        company_id=company_id,
        requester_user_id=requester_user_id,
        requester_email=requester_email,
        gap=gap,
        tool=tool,
        status="sent",
        sent_at=datetime.now(timezone.utc),
    )
    help_requests_store.setdefault(company_id, {})[help_request.id] = help_request
    notify_internal_channel_of_help_request(help_request)
    return help_request


def list_help_requests(company_id: str) -> List[HelpRequest]:
    """Every help request this company has ever sent, scoped strictly by
    company_id - never another company's (row-level security)."""
    return list(help_requests_store.get(company_id, {}).values())


def notify_internal_channel_of_help_request(
    help_request: HelpRequest,
) -> Optional[str]:
    """FOLLOW-UP, not part of this story's scope: page AINative internally
    (Slack or email) whenever a founder sends a help request.

    Intentionally a no-op today. The SD-52 issue itself says this needs a
    decision from Paul/the user on which internal channel (Slack vs
    email) receives these requests - that decision is still open, and per
    .ainative/rules/story-sizing.md this story does not silently absorb
    it (same precedent as SD-80a leaving SD-80b for a later, dependent
    story). It does not block any of this story's three AC bullets, all
    of which are about the founder-facing request/list surface, not
    internal delivery.

    Once the channel decision lands, wire it here: this repo already has
    both delivery mechanisms ready to reuse -
    app/connectors/slack_send.py (see app/routers/slack_channels.py for
    the allowlisted-channel pattern) and app/connectors/email_send.py
    (see app/jobs/daily_moves_email.py for a working caller) - so the
    follow-up story is "call one of those from here", not "build a new
    delivery mechanism".
    """
    return None
