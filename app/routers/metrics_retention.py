"""SD-27: As a CEO, I want GRR, NRR and CAC on the scorecard, so that I
see retention and acquisition cost.

Endpoints:
- GET /companies/{id}/metrics/retention
- GET /companies/{id}/metrics/cac

Matches the SD-27 issue's own named endpoints. Reads this company's
synced Stripe subscription rows (app/stores/crm_records.py, SD-15),
scoped strictly by company_id — one company's subscriptions are never
reachable through another company's id (row-level security, same
pattern as app/routers/enterprise_outliers.py and
app/routers/churn_risk.py).

`period_start`/`period_end` are optional query params (ISO date,
YYYY-MM-DD); with neither given, the trailing calendar month (today back
30 days) is used as a sensible default period.
"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.ainative_auth import require_ainative_user
from app.metrics.retention import CacMetric, RetentionMetrics, calculate_cac, calculate_retention
from app.stores.companies import companies_store
from app.stores.crm_records import records_for_company

router = APIRouter()

_DEFAULT_PERIOD_DAYS = 30


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _resolve_period(period_start: date | None, period_end: date | None) -> tuple[date, date]:
    """Default to the trailing calendar month when no period is given."""
    if period_end is None:
        period_end = date.today()
    if period_start is None:
        period_start = period_end - timedelta(days=_DEFAULT_PERIOD_DAYS)
    return period_start, period_end


def _subscriptions_for(company_id: str) -> list[dict]:
    return [
        row
        for row in records_for_company(company_id, tool="stripe")
        if row.get("record_type") == "subscription"
    ]


@router.get(
    "/companies/{company_id}/metrics/retention",
    response_model=RetentionMetrics,
)
async def get_retention(
    company_id: str,
    period_start: date | None = Query(default=None),
    period_end: date | None = Query(default=None),
    user: dict = Depends(require_ainative_user),
) -> RetentionMetrics:
    _require_company(company_id)

    start, end = _resolve_period(period_start, period_end)
    subscriptions = _subscriptions_for(company_id)
    return calculate_retention(subscriptions, start, end)


@router.get(
    "/companies/{company_id}/metrics/cac",
    response_model=CacMetric,
)
async def get_cac(
    company_id: str,
    period_start: date | None = Query(default=None),
    period_end: date | None = Query(default=None),
    user: dict = Depends(require_ainative_user),
) -> CacMetric:
    _require_company(company_id)

    start, end = _resolve_period(period_start, period_end)
    subscriptions = _subscriptions_for(company_id)
    return calculate_cac(subscriptions, start, end)
