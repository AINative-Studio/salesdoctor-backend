"""SD-50: As a founder, I want to lock three agreed changes with my coach,
so that advice sticks between calls.

Acceptance criteria:
- Three changes can be saved with a name and date.
- They show on the dashboard and feed Today's Moves.

Endpoints:
- PUT /companies/{id}/agreed-changes
- GET /companies/{id}/agreed-changes

"Code to reuse" on the SD-50 issue: "None found. Build new. Mostly data
modeling + a feed hookup into SD-33's ranking." Confirmed by reading
app/routers/moves.py and app/stores/moves.py — SD-33 already ships the
company-scoped moves store and ranking this story hooks into. Locking a
batch of agreed changes here appends one Today's Move per change (via
SD-33's own `record_move`), for the "Executive" role, linking back to the
`agreed_change` "KPI" slot — same append-only contract SD-34's "add your
own move" uses, not a second feed mechanism.

"They show on the dashboard" (AC) is served by the GET endpoint below;
"the dashboard" itself is out of scope for this backend story (no
frontend ships from this repo).

DoD:
- Starts with a failing test: tests/test_agreed_changes.py's red commit.
- Read-only connectors: N/A — this only ever touches this service's own
  agreed-changes and moves stores, never an external connector.
- No AI arithmetic: locking a change is a plain, caller-supplied
  (name, date) pair; nothing here is computed or inferred by a model.
- Row-level security test passes: agreed changes are looked up and
  written strictly by company_id, and a dedicated test proves company A's
  agreed changes are unreachable via company B's id.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.stores.agreed_changes import (
    MAX_AGREED_CHANGES,
    AgreedChange,
    get_agreed_changes,
    lock_agreed_changes,
)
from app.stores.companies import companies_store
from app.stores.moves import record_move

router = APIRouter()

AGREED_CHANGE_ROLE = "Executive"
AGREED_CHANGE_KPI = "agreed_change"
# Fixed urgency for a freshly locked agreed change: high enough to surface
# near the top of Today's Moves (deterministic — no AI arithmetic, DoD),
# same style as the fixed scores other producer stories hard-code today.
AGREED_CHANGE_MOVE_URGENCY = 8.0


class AgreedChangeItem(BaseModel):
    name: str = Field(min_length=1)
    agreed_date: date


class LockAgreedChangesRequest(BaseModel):
    changes: list[AgreedChangeItem] = Field(min_length=1, max_length=MAX_AGREED_CHANGES)


class AgreedChangesResponse(BaseModel):
    changes: list[AgreedChange]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/agreed-changes", response_model=AgreedChangesResponse)
async def get_company_agreed_changes(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> AgreedChangesResponse:
    """This company's currently-locked agreed changes (AC: "show on the
    dashboard") — scoped strictly to this company_id (row-level
    security)."""
    _require_company(company_id)
    return AgreedChangesResponse(changes=get_agreed_changes(company_id))


@router.put("/companies/{company_id}/agreed-changes", response_model=AgreedChangesResponse)
async def put_company_agreed_changes(
    company_id: str,
    body: LockAgreedChangesRequest,
    user: dict = Depends(require_ainative_user),
) -> AgreedChangesResponse:
    """Lock this company's full set of agreed changes (AC: "Three changes
    can be saved with a name and date"), replacing whatever set was locked
    before. Each locked change also feeds Today's Moves (AC: "feed Today's
    Moves") by appending one move per change via SD-33's `record_move` —
    scoped strictly to this company_id (row-level security)."""
    _require_company(company_id)

    locked = lock_agreed_changes(
        company_id,
        [change.model_dump() for change in body.changes],
    )

    for change in locked:
        record_move(
            company_id,
            role=AGREED_CHANGE_ROLE,
            kpi=AGREED_CHANGE_KPI,
            title=f"Agreed change: {change.name}",
            urgency_score=AGREED_CHANGE_MOVE_URGENCY,
        )

    return AgreedChangesResponse(changes=locked)
