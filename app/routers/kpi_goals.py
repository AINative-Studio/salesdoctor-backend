"""SD-24: As a CEO, I want to set a goal on each KPI, so that status
means something.

Acceptance criteria:
- A goal can be set and changed.
- Status is calculated in code from value and goal.

Endpoint: PUT /companies/{id}/kpis/{kpi}/goal

SD-19 ("A scorecard with six headline KPIs") has since merged and
already built the real place for this story to write into:
app/stores/kpis.py's `kpi_goals_store` (keyed by (company_id, kpi)) and
its `goal_for` reader, which app/routers/kpis.py's `_build_scorecard`
already calls on every scorecard read and already feeds into
`_compute_status` (on_track / behind / unknown). SD-19 shipped that
store and reader specifically so this story would not need a second,
parallel store or a second status vocabulary — its own docstring says
so directly. This router adds the one thing SD-19 deliberately left
out: a writer. `set_goal` (added alongside `goal_for` in
app/stores/kpis.py, not relocated elsewhere) is that writer, and this
endpoint's response reuses `app.routers.kpis`'s own `_compute_status`
so a goal set here and a goal read back through GET
/companies/{id}/kpis always agree on what status it produces.

DoD:
- Starts with a failing test: tests/test_kpi_goals.py's red commit.
- Read-only connectors: N/A — this endpoint only reads/writes this
  service's own in-process stores; nothing here calls out to or writes
  back to an external connector.
- No AI arithmetic: status is `app.routers.kpis._compute_status`, a
  plain, deterministic comparison of two floats — no model call
  computes or touches this value, and the request body has no field a
  caller could use to set status directly (see
  test_status_is_never_hand_set_only_computed_from_value_and_goal).
- Row-level security test passes: a goal is scoped strictly by
  company_id and gated on company membership, same fail-closed pattern
  as app/routers/members.py's `_require_company_member` — a non-member
  gets 403, and one company's goal is never reachable via another
  company's id.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.routers.kpis import _compute_status
from app.stores.companies import companies_store
from app.stores.kpi_history import readings_for_kpi
from app.stores.kpis import goal_for, set_goal
from app.stores.members import members_store

router = APIRouter()


class SetGoalRequest(BaseModel):
    """Only a goal can be set through this endpoint. There is
    deliberately no `status` field here — status is never an input,
    only ever a computed output (see module docstring)."""

    goal: float


class GoalResponse(BaseModel):
    kpi: str
    goal: float
    status: str


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_company_member(company_id: str, user: dict) -> None:
    """Only a member of this company may set its goals. Fails closed
    (403) for anyone else, including an otherwise-authenticated
    AINative user who simply isn't on this company — same pattern as
    app/routers/members.py's `_require_company_member`."""
    roster = members_store.get(company_id, {})
    if not any(m["user_id"] == user["user_id"] for m in roster.values()):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Not a member of this company"
        )


@router.put("/companies/{company_id}/kpis/{kpi}/goal", response_model=GoalResponse)
async def set_kpi_goal(
    company_id: str,
    kpi: str,
    body: SetGoalRequest,
    user: dict = Depends(require_ainative_user),
) -> GoalResponse:
    """Set or change the goal for one company's one KPI (AC: "A goal
    can be set and changed" — this always replaces any previous goal),
    and return the status computed fresh from the latest stored
    reading vs. this goal, using the exact same `_compute_status` the
    scorecard (app/routers/kpis.py) uses — "unknown" whenever there is
    no reading yet to compare against, never a fabricated on/behind
    guess (code-quality.md: "a value that couldn't be computed shows as
    missing, never silently as zero").
    """
    _require_company(company_id)
    _require_company_member(company_id, user)

    set_goal(company_id, kpi, body.goal)

    readings = readings_for_kpi(company_id, kpi)
    latest_value = readings[-1].value if readings else None
    goal = goal_for(company_id, kpi)
    computed_status = _compute_status(latest_value, goal)

    return GoalResponse(kpi=kpi, goal=goal, status=computed_status)
