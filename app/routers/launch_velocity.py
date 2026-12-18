"""SD-30: As a CS leader, I want onboarding launch velocity, so that I see
who is slow to launch.

Endpoint: GET /companies/{id}/metrics/launch-velocity

Matches the SD-30 issue's own named endpoint. Reads this company's sign-up
time (app/stores/companies.py, SD-02) and monitoring-step completion time
(app/stores/setup_progress.py, SD-62/63), scoped strictly by company_id —
one company's launch velocity is never reachable through another
company's id (row-level security, same pattern as
app/routers/churn_risk.py and app/routers/metrics_funnel.py).

DoD:
- Read-only connectors: N/A — this only ever reads this service's own
  companies and setup-progress stores, never an external connector.
- No AI arithmetic: app.metrics.launch_velocity.calculate_launch_velocity
  is plain, deterministic timedelta math.
- Row-level security test passes: see
  tests/test_launch_velocity.py's
  test_launch_velocity_is_scoped_to_its_own_company_row_level_security.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.metrics.launch_velocity import LaunchVelocity, calculate_launch_velocity
from app.stores.companies import companies_store
from app.stores.setup_progress import get_monitoring_completed_at

router = APIRouter()


def _require_company(company_id: str) -> dict:
    company = companies_store.get(company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


@router.get(
    "/companies/{company_id}/metrics/launch-velocity",
    response_model=LaunchVelocity,
)
async def get_launch_velocity(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> LaunchVelocity:
    company = _require_company(company_id)

    created_at = company["created_at"]
    if isinstance(created_at, str):
        created_at = datetime.fromisoformat(created_at)

    monitoring_completed_at_raw = get_monitoring_completed_at(company_id)
    monitoring_completed_at = (
        datetime.fromisoformat(monitoring_completed_at_raw)
        if monitoring_completed_at_raw
        else None
    )

    return calculate_launch_velocity(
        created_at, monitoring_completed_at, datetime.now(timezone.utc)
    )
