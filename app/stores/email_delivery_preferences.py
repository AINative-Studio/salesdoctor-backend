"""In-process email delivery-preference store, keyed by (company_id,
member_id).

SD-40 scope: give each member of a company their own on/off switch for
the morning moves email (AC: "Nothing is sent to a person who turned it
off"). Same deliberate in-memory scope, and same (company_id, member_id)
keying, as app/stores/delivery_preferences.py (SD-58's Slack equivalent)
and app/stores/members.py (SD-05) — ahead of SD-04's real
dedicated-Postgres RLS table.

This is a separate store from delivery_preferences.py (Slack) rather than
a shared one: the two channels have different shapes (Slack needs a
channel id and delivery time; email needs only the member's own email
address, already on their roster row, plus the opt-out switch) and the
SD-40 issue calls the opt-out flag out as new, standalone scope, not an
extension of SD-58's Slack preference row.

Unlike the Slack preference (which defaults a member to no delivery until
a channel is explicitly configured), email delivery defaults to *on* —
the SD-40 acceptance criteria is "nothing is sent to a person who turned
it off," which only requires suppressing an explicit opt-out, not
requiring an explicit opt-in. A member with no preference row at all is
therefore still eligible for delivery, keyed only by whether they have a
usable email address and a non-empty set of moves.

Keyed by company_id first so one company's preferences are never
reachable through another company's id (row-level security, enforced
here since there is no per-table RLS policy yet) — same pattern as
members_store, moves_store and delivery_preferences_store.
"""
from typing import Dict, Optional

from pydantic import BaseModel


class EmailDeliveryPreference(BaseModel):
    """One member's opt-in/opt-out setting for the morning moves email."""

    company_id: str
    member_id: str
    enabled: bool = True


# company_id -> {member_id: EmailDeliveryPreference}
email_delivery_preferences_store: Dict[str, Dict[str, EmailDeliveryPreference]] = {}


def get_email_delivery_preference(
    company_id: str, member_id: str
) -> Optional[EmailDeliveryPreference]:
    """One member's email delivery preference, or None if never set.
    Scoped strictly by company_id — a member_id that belongs to a
    different company is never returned (row-level security)."""
    return email_delivery_preferences_store.get(company_id, {}).get(member_id)


def set_email_delivery_preference(
    company_id: str,
    member_id: str,
    enabled: bool,
) -> EmailDeliveryPreference:
    """Create or replace one member's email delivery preference. Always
    written under this exact (company_id, member_id) pair, never another
    company's bucket."""
    pref = EmailDeliveryPreference(
        company_id=company_id,
        member_id=member_id,
        enabled=enabled,
    )
    email_delivery_preferences_store.setdefault(company_id, {})[member_id] = pref
    return pref


def is_email_delivery_enabled(company_id: str, member_id: str) -> bool:
    """Whether this member should receive the morning moves email.
    Defaults to True when no preference row exists at all — only an
    explicit opt-out (enabled=False) suppresses delivery (AC: "Nothing is
    sent to a person who turned it off"). Scoped strictly by company_id —
    never reads another company's preference for the same member_id."""
    pref = get_email_delivery_preference(company_id, member_id)
    if pref is None:
        return True
    return pref.enabled
