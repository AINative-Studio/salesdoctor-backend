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

SD-34: As a user, I want to check off a move, so that the team knows it's
done.

Endpoint: PATCH /companies/{id}/moves/{move_id}

Acceptance criteria:
- Checking a move updates it for the whole team: `done` lives on the
  shared Move record itself (app/stores/moves.py's `set_move_done`), not
  per-viewer state, so the toggle is visible to every subsequent reader.
- A person can add their own move: POST /companies/{id}/moves, scoped to
  the same company-id row-level security as the GET and PATCH endpoints.

"Code to reuse" on the SD-34 issue: "None found. Build new." — confirmed:
SD-34 only had to wait on SD-33's move model/store landing first (see the
re-queuing comment on the issue); once that structural piece existed,
toggling `done` and appending a new move are both small, direct additions
to that same store — no other service or repo has anything to reuse here.

DoD:
- Starts with a failing test: tests/test_moves.py's SD-34 section.
- Read-only connectors: N/A — same as SD-33, this never calls an external
  connector.
- No AI arithmetic: `done` is a plain boolean flip; nothing here is
  computed or ranked by a model.
- Row-level security test passes: a move can only be read or toggled
  through the company_id it actually belongs to (see
  test_checking_a_move_is_scoped_to_its_own_company_row_level_security).
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.moves import Move, get_move, moves_for_role, record_move, set_move_done

router = APIRouter()

MAX_MOVES_PER_ROLE = 5


class MovesResponse(BaseModel):
    role: str
    moves: list[Move]


class CreateMoveRequest(BaseModel):
    role: str
    kpi: str
    title: str = Field(min_length=1)
    urgency_score: float = 0.0


class UpdateMoveRequest(BaseModel):
    done: bool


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


@router.post(
    "/companies/{company_id}/moves",
    response_model=Move,
    status_code=status.HTTP_201_CREATED,
)
async def add_move(
    company_id: str,
    body: CreateMoveRequest,
    user: dict = Depends(require_ainative_user),
) -> Move:
    """SD-34 AC: 'A person can add their own move.' Appends a new move for
    this company — never overwrites an existing one (record_move's own
    append-only contract)."""
    _require_company(company_id)

    return record_move(
        company_id,
        role=body.role,
        kpi=body.kpi,
        title=body.title,
        urgency_score=body.urgency_score,
    )


@router.patch("/companies/{company_id}/moves/{move_id}", response_model=Move)
async def update_move(
    company_id: str,
    move_id: str,
    body: UpdateMoveRequest,
    user: dict = Depends(require_ainative_user),
) -> Move:
    """SD-34 AC: 'Checking a move updates it for the whole team.' Toggles
    `done` on the shared move record, scoped strictly to this company_id
    (row-level security) — a move belonging to another company 404s here,
    same as an unknown move_id."""
    _require_company(company_id)

    if get_move(company_id, move_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Move not found")

    move = set_move_done(company_id, move_id, body.done)
    return move
