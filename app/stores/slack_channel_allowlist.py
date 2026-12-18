"""In-process Slack approved-channel allow-list, keyed by company_id.

SD-57 scope only: give each company its own set of approved private
Slack channel IDs, so one company's approved channels (and anything
synced from them) can never be read back through another company's id —
same deliberate in-memory scope as app/stores/companies.py (SD-02) and
app/stores/connection_credentials.py (SD-08), ahead of SD-04's real
dedicated-Postgres RLS table. Swapping this dict for the real table is
SD-04's job, not SD-57's.

Per the SD-57 gap analysis: the platform's existing OAuth connect
endpoint (core's /connections/authorize) has no allow-list enforcement
point at all — this store, plus SlackConnector's use of it, is the new
work the story calls for (AC: "It reads only approved private
channels").
"""
from typing import Dict, Set

#: company_id -> set of approved Slack channel ids
slack_channel_allowlist_store: Dict[str, Set[str]] = {}


def approve_channel(company_id: str, channel_id: str) -> Set[str]:
    """Add one channel id to this company's approved set. Idempotent —
    approving an already-approved channel is a no-op."""
    approved = slack_channel_allowlist_store.setdefault(company_id, set())
    approved.add(channel_id)
    return set(approved)


def revoke_channel(company_id: str, channel_id: str) -> Set[str]:
    """Remove one channel id from this company's approved set, if present."""
    approved = slack_channel_allowlist_store.setdefault(company_id, set())
    approved.discard(channel_id)
    return set(approved)


def set_approved_channels(company_id: str, channel_ids: list[str]) -> Set[str]:
    """Replace this company's entire approved set."""
    approved = set(channel_ids)
    slack_channel_allowlist_store[company_id] = approved
    return set(approved)


def approved_channels_for_company(company_id: str) -> Set[str]:
    """This company's approved channel ids. Never another company's —
    looked up strictly by company_id, defaulting to empty (no channel is
    approved until explicitly allow-listed)."""
    return set(slack_channel_allowlist_store.get(company_id, set()))


def is_channel_approved(company_id: str, channel_id: str) -> bool:
    return channel_id in approved_channels_for_company(company_id)
