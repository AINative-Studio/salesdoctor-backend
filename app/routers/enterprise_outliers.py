"""SD-32: As a CEO, I want to split out outlier enterprise deals, so that
averages are honest.

Endpoints:
- GET /companies/{id}/metrics/enterprise-outliers            the current
                                                               split, read
                                                               from this
                                                               company's
                                                               synced
                                                               HubSpot
                                                               deals
- PUT /companies/{id}/metrics/enterprise-outliers/threshold   set this
                                                               company's
                                                               own "set
                                                               size" (the
                                                               AC names a
                                                               size rule
                                                               but leaves
                                                               the number
                                                               to each
                                                               company,
                                                               same as
                                                               SD-14's
                                                               cleaning
                                                               rules being
                                                               per-company
                                                               configurable)

Deals come from app/stores/crm_records.py, scoped strictly by
company_id — one company's deals (and its saved threshold) are never
reachable through another company's id (row-level security, same pattern
as app/routers/cleaning_rules.py and app/routers/kpi_trend.py).
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.metrics.enterprise_outliers import OutlierSplit, split_outliers
from app.stores.companies import companies_store
from app.stores.crm_records import records_for_company
from app.stores.enterprise_outlier_rules import get_threshold, set_threshold

router = APIRouter()


class ThresholdRequest(BaseModel):
    threshold: float


class ThresholdResponse(BaseModel):
    threshold: float


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get(
    "/companies/{company_id}/metrics/enterprise-outliers",
    response_model=OutlierSplit,
)
async def get_enterprise_outliers(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> OutlierSplit:
    _require_company(company_id)

    deals = [
        row
        for row in records_for_company(company_id)
        if row.get("record_type") == "deal"
    ]
    threshold = get_threshold(company_id)
    return split_outliers(deals, threshold)


@router.put(
    "/companies/{company_id}/metrics/enterprise-outliers/threshold",
    response_model=ThresholdResponse,
)
async def put_enterprise_outliers_threshold(
    company_id: str,
    body: ThresholdRequest,
    user: dict = Depends(require_ainative_user),
) -> ThresholdResponse:
    _require_company(company_id)
    threshold = set_threshold(company_id, body.threshold)
    return ThresholdResponse(threshold=threshold)
