"""SD-33: As a user, I want Today's Moves for my role, so that I know what
to do now.

Endpoint: GET /companies/{id}/moves

Acceptance criteria:
- Each role sees at most five moves, most urgent first.
- Each move links to the KPI behind it.

"Code to reuse" on the SD-33 issue: "Build new. None found. Non-trivial
ranking algorithm disguised as a simple list — needs a defined urgency
score across heterogeneous move types." Confirmed by reading the PRD and
the rest of the sprint-2 backlog (docs/prd.md's "Accounts, moves and
alerts" row, SD-33 to SD-40): the heterogeneous move types this will
eventually rank — Paul's four alert rules (SD-36), Account Health flags
(SD-35), missed-goal moves (depends on SD-24) — are each still-open,
unbuilt stories with no computable data in this repo yet. This story ships
only the structural piece those stories will feed: a company-scoped moves
store (app/stores/moves.py) plus this read endpoint that ranks and caps
whatever moves exist. Same sequencing as kpi_history.py shipping ahead of
SD-19 (see that module's docstring) — swapping a producer story's fake/no
data for real alert and account-health data is each of those stories' own
job, not this one's.

DoD:
- Starts with a failing test: tests/test_moves.py's red commit.
- Read-only connectors: N/A — this endpoint reads this service's own
  moves store, not an external tool; nothing here calls out to or writes
  back to a connector.
- No AI arithmetic: ranking is plain, deterministic Python (urgency_score
  descending, then created_at ascending) — no model call computes or
  touches the ordering.
- Row-level security test passes: moves are looked up strictly by
  company_id, and a dedicated test (same pattern as test_kpi_trend.py and
  test_members.py) proves company A's moves are unreachable via company
  B's id.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.moves import Move, moves_for_role

router = APIRouter()

MAX_MOVES_PER_ROLE = 5


class MovesResponse(BaseModel):
    role: str
    moves: list[Move]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/moves", response_model=MovesResponse)
async def get_moves(
    company_id: str,
    role: str,
    user: dict = Depends(require_ainative_user),
) -> MovesResponse:
    """This company's Today's Moves for one role: at most five, most
    urgent first (AC), each already carrying the `kpi` it links back to.
    """
    _require_company(company_id)

    moves = moves_for_role(company_id, role, limit=MAX_MOVES_PER_ROLE)
    return MovesResponse(role=role, moves=moves)
