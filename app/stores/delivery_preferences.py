"""In-process Slack delivery-preference store, keyed by (company_id,
member_id).

SD-58 scope: give each member of a company their own Slack delivery
setting for their daily moves — a Slack channel/DM target, a delivery
time, and an on/off switch (AC: "A person can turn it off"). Same
deliberate in-memory scope as app/stores/members.py (SD-05) and
app/stores/moves.py (SD-33), ahead of SD-04's real dedicated-Postgres RLS
table.

Keyed by company_id first so one company's delivery preferences are never
reachable through another company's id (row-level security, enforced here
since there is no per-table RLS policy yet) — same pattern as
members_store and moves_store.
"""
from datetime import time
from typing import Dict, Optional

from pydantic import BaseModel


class DeliveryPreference(BaseModel):
    """One member's Slack delivery setting for their daily moves."""

    company_id: str
    member_id: str
    enabled: bool = True
    slack_channel: Optional[str] = None
    delivery_time: time = time(9, 0)


# company_id -> {member_id: DeliveryPreference}
delivery_preferences_store: Dict[str, Dict[str, DeliveryPreference]] = {}


def get_delivery_preference(
    company_id: str, member_id: str
) -> Optional[DeliveryPreference]:
    """One member's delivery preference, or None if never set. Scoped
    strictly by company_id — a member_id that belongs to a different
    company is never returned (row-level security)."""
    return delivery_preferences_store.get(company_id, {}).get(member_id)


def set_delivery_preference(
    company_id: str,
    member_id: str,
    enabled: bool,
    slack_channel: Optional[str] = None,
    delivery_time: time = time(9, 0),
) -> DeliveryPreference:
    """Create or replace one member's delivery preference. Always written
    under this exact (company_id, member_id) pair, never another
    company's bucket."""
    pref = DeliveryPreference(
        company_id=company_id,
        member_id=member_id,
        enabled=enabled,
        slack_channel=slack_channel,
        delivery_time=delivery_time,
    )
    delivery_preferences_store.setdefault(company_id, {})[member_id] = pref
    return pref


def enabled_preferences_for_company(company_id: str) -> list[DeliveryPreference]:
    """Every member of this company with delivery currently turned on.
    Scoped strictly by company_id — never includes another company's
    members, even ones with the same member_id (row-level security)."""
    return [
        pref
        for pref in delivery_preferences_store.get(company_id, {}).values()
        if pref.enabled
    ]
