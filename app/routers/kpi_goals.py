"""SD-24: As a CEO, I want to set a goal on each KPI, so that status
means something.

Acceptance criteria:
- A goal can be set and changed.
- Status is calculated in code from value and goal.

Endpoint: PUT /companies/{id}/kpis/{kpi}/goal

DoD:
- Starts with a failing test: tests/test_kpi_goals.py's red commit.
- Read-only connectors: N/A — this endpoint only reads/writes this
  service's own in-process stores; nothing here calls out to or writes
  back to an external connector.
- No AI arithmetic: `app.stores.kpi_goals.compute_status` is a plain,
  deterministic comparison of two floats — no model call computes or
  touches this value, and the request body has no field a caller could
  use to set status directly (see test_status_is_never_hand_set_only_
  computed_from_value_and_goal).
- Row-level security test passes: a goal is scoped strictly by
  company_id and gated on company membership, same fail-closed pattern
  as app/routers/members.py's `_require_company_member` — a non-member
  gets 403, and one company's goal is never reachable via another
  company's id.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.kpi_goals import compute_status, get_goal, set_goal
from app.stores.kpi_history import readings_for_kpi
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
    status: str | None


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
    reading vs. this goal (AC: "Status is calculated in code from value
    and goal").

    A KPI with no reading yet has nothing to compare the goal against:
    `status` is None rather than a fabricated on/off-track guess
    (code-quality.md: "a value that couldn't be computed shows as
    missing, never silently as zero").
    """
    _require_company(company_id)
    _require_company_member(company_id, user)

    set_goal(company_id, kpi, body.goal)

    readings = readings_for_kpi(company_id, kpi)
    latest_value = readings[-1].value if readings else None
    goal = get_goal(company_id, kpi)
    computed_status = compute_status(latest_value, goal)

    return GoalResponse(kpi=kpi, goal=goal, status=computed_status)
