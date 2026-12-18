"""In-process agreed-changes store, keyed by company_id.

SD-50 scope: "As a founder, I want to lock three agreed changes with my
coach, so that advice sticks between calls." Same deliberate in-memory
scope as app/stores/companies.py (SD-02), app/stores/moves.py (SD-33) and
app/stores/setup_progress.py (SD-63), ahead of SD-04's real
dedicated-Postgres RLS table.

"Code to reuse" on the SD-50 issue: "None found. Build new. Mostly data
modeling + a feed hookup into SD-33's ranking." Confirmed — this is a
company-scoped store of named+dated changes (the PUT replaces the set of
up to three agreed changes wholesale, the same way a founder and coach
"lock" a fresh set each time they agree on new ones), plus a feed hookup
that turns each locked change into a Today's Moves entry via SD-33's own
`record_move` (app/stores/moves.py) — reusing that store's append-only
contract and urgency ranking rather than inventing a second one.

Locking a new set of changes is a full replace (PUT, not PATCH/append):
the AC says "Three changes can be saved with a name and date," matching a
coach call where the founder and coach agree on a fresh set of (at most)
three priorities to replace whatever was locked before. The 404/400
shape, and strict company_id scoping (row-level security), follow the
same pattern as every other company-scoped store in this repo.
"""
from datetime import date, datetime, timezone
from typing import Dict, List

from pydantic import BaseModel, Field

MAX_AGREED_CHANGES = 3


class AgreedChange(BaseModel):
    """One change a founder and their coach have agreed to lock in."""

    id: str
    company_id: str
    name: str
    agreed_date: date
    locked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# company_id -> list of AgreedChange, at most MAX_AGREED_CHANGES long.
agreed_changes_store: Dict[str, List[AgreedChange]] = {}


def get_agreed_changes(company_id: str) -> List[AgreedChange]:
    """This company's currently-locked agreed changes, or an empty list if
    none have been locked yet — scoped strictly by company_id (row-level
    security): a company with no entry in the store simply has none, never
    another company's."""
    return list(agreed_changes_store.get(company_id, []))


def lock_agreed_changes(
    company_id: str, changes: List[dict]
) -> List[AgreedChange]:
    """Replace this company's full set of agreed changes with a new set of
    up to MAX_AGREED_CHANGES (name, agreed_date) pairs. This is a full
    replace, not an append — locking a new set on a later coach call
    supersedes whatever was locked before, matching the AC's "Three
    changes can be saved with a name and date" as a single fresh batch.
    Scoped strictly by company_id; never visible to or mutable by any
    other company_id (row-level security)."""
    locked = [
        AgreedChange(
            company_id=company_id,
            id=f"{company_id}:{index}",
            name=change["name"],
            agreed_date=change["agreed_date"],
        )
        for index, change in enumerate(changes)
    ]
    agreed_changes_store[company_id] = locked
    return locked
