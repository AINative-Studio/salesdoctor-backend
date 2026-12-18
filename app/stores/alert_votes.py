"""SD-38: in-process store of each alert's current vote, keyed by
company_id then alert_id -- same deliberate in-process scope as this
repo's other stores (app/stores/companies.py (SD-02),
app/stores/alerts.py (SD-39), app/stores/moves.py (SD-33)) ahead of
SD-04's real dedicated-Postgres RLS table.

The vote's content lives in the platform feedback service (AC: "Votes
are stored through the platform feedback service") -- every vote is
written there via app/connectors/rlhf_feedback.py. This store only
caches two things locally so a changed vote (AC: "and can be changed")
doesn't have to re-derive them on every call:

- the current vote value, so GET-shaped reads (and the PUT response)
  don't have to ask the platform service for it back;
- the interaction_id core's log_interaction returned the first time
  this alert was voted on, so a later vote reuses that same interaction
  (core's rlhf_feedback.interaction_id is a real foreign key into
  rlhf_interactions -- see app/connectors/rlhf_feedback.py's docstring)
  instead of logging a duplicate interaction per vote.
"""
from typing import Dict, Literal, Optional, TypedDict

Vote = Literal["useful", "noise"]


class AlertVoteRecord(TypedDict):
    vote: Vote
    interaction_id: str


# company_id -> alert_id -> AlertVoteRecord
alert_votes_store: Dict[str, Dict[str, AlertVoteRecord]] = {}


def get_vote_record(company_id: str, alert_id: str) -> Optional[AlertVoteRecord]:
    """This alert's current vote record, or None if it has never been
    voted on. Scoped strictly by company_id: an alert_id that belongs to
    a different company is never returned (row-level security)."""
    return alert_votes_store.get(company_id, {}).get(alert_id)


def record_vote(
    company_id: str, alert_id: str, vote: Vote, interaction_id: str
) -> AlertVoteRecord:
    """Save or overwrite this alert's vote (AC: "a vote ... can be
    changed") under this exact company_id, carrying forward the
    interaction_id so later votes keep reusing the same logged
    interaction."""
    record: AlertVoteRecord = {"vote": vote, "interaction_id": interaction_id}
    alert_votes_store.setdefault(company_id, {})[alert_id] = record
    return record
