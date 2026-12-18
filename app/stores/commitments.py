"""In-process commitments store, keyed by company_id.

SD-90 scope: "As a company, I want the coach to remember what we agreed,
so that follow-through is tracked." Same deliberate in-memory scope as
app/stores/companies.py (SD-02), app/stores/moves.py (SD-33) and
app/stores/agreed_changes.py (SD-50), ahead of SD-04's real
dedicated-Postgres RLS table.

This is deliberately a different shape from SD-50's agreed_changes_store:
that story locks a fixed set of at most three priorities (PUT replaces
the whole set each coach call). A commitment here is an append-only log
entry -- every commitment ever agreed stays recorded (code-quality.md:
"history is append-only where it represents an audit trail"), and the
story's own AC ("recalled by date") only makes sense against a growing
history, not a wholesale-replaced set of three. Nothing in this story's
scope overlaps or absorbs SD-50's -- a founder can have both a locked
top-3 (SD-50) and a longer append-only commitments log (this story) at
the same time.

Keyed by company_id so one company's commitments are never reachable
through another company's id (row-level security, enforced here the same
way every other in-process store in this repo enforces it, ahead of
SD-04's real dedicated-Postgres RLS policy).
"""
import uuid
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class Commitment(BaseModel):
    """One thing a company and its coach agreed to, with the date they
    agreed to it (separate from `created_at`, the record's own write
    time) so recall-by-date reflects when the commitment was made, not
    when this row happened to be inserted."""

    id: str
    company_id: str
    text: str
    agreed_date: date
    recorded_by_email: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    zeromemory_mirrored: bool = False


# company_id -> {commitment_id: Commitment}
commitments_store: Dict[str, Dict[str, Commitment]] = {}


def record_commitment(
    company_id: str,
    text: str,
    agreed_date: date,
    recorded_by_email: str,
    zeromemory_mirrored: bool,
) -> Commitment:
    commitment = Commitment(
        id=str(uuid.uuid4()),
        company_id=company_id,
        text=text,
        agreed_date=agreed_date,
        recorded_by_email=recorded_by_email,
        zeromemory_mirrored=zeromemory_mirrored,
    )
    commitments_store.setdefault(company_id, {})[commitment.id] = commitment
    return commitment


def commitments_for_company(
    company_id: str,
    agreed_date: Optional[date] = None,
    agreed_from: Optional[date] = None,
    agreed_to: Optional[date] = None,
) -> List[Commitment]:
    """AC: 'They can be recalled by date.' `agreed_date` recalls exactly
    one day; `agreed_from`/`agreed_to` recall an inclusive range (either
    bound alone is a valid open-ended range). With no filter at all, every
    commitment for this company is returned -- "saved and listed" with no
    date filter applied is still a valid, in-scope read.

    Scoped strictly by company_id (row-level security): a commitment
    saved under a different company_id is never considered here, never
    returned, regardless of which date filters are passed.
    """
    rows = list(commitments_store.get(company_id, {}).values())
    if agreed_date is not None:
        rows = [c for c in rows if c.agreed_date == agreed_date]
    if agreed_from is not None:
        rows = [c for c in rows if c.agreed_date >= agreed_from]
    if agreed_to is not None:
        rows = [c for c in rows if c.agreed_date <= agreed_to]
    return rows
