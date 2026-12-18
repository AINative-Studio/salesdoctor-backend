"""SD-31a: As a CS leader, I want a churn risk score from inactivity and
launch status, so that silent accounts show up early even before
support-ticket data is connected.

Endpoint:
- GET /companies/{id}/metrics/churn-risk

Matches the SD-31 issue's own named endpoint. Reads this company's
sync-run history (app/stores/sync_runs.py, SD-11/12) and setup progress
(app/stores/setup_progress.py, SD-62/63), scoped strictly by
company_id — one company's sync history and setup progress are never
reachable through another company's id (row-level security, same pattern
as app/routers/enterprise_outliers.py and app/routers/cleaning_rules.py).

SD-31b (add the support-ticket signal once a support tool is connected,
sprint 3) is tracked as separate follow-up work, not built here — see
docs/gap-analysis.md's Proposed splits section.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.metrics.churn_risk import ChurnRisk, calculate_churn_risk
from app.stores.companies import companies_store
from app.stores.setup_progress import get_completed_steps
from app.stores.sync_runs import all_runs

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get(
    "/companies/{company_id}/metrics/churn-risk",
    response_model=ChurnRisk,
)
async def get_churn_risk(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> ChurnRisk:
    _require_company(company_id)

    sync_runs = all_runs(company_id)
    completed_steps = get_completed_steps(company_id)

    return calculate_churn_risk(sync_runs, completed_steps, datetime.now(timezone.utc))
