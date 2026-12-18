"""SD-29a: As a sales leader, I want funnel conversion rates calculated in
code, so that I see where deals stall.

Endpoint: GET /companies/{id}/metrics/funnel

Scope note (see docs/gap-analysis.md, SD-29 row and Proposed splits, and
app/metrics/funnel.py's module docstring): the SD-29 issue bundles three
distinct behaviors into one 3pt story. This router implements only the
stage-conversion-rate slice (SD-29a in the gap analysis' draft split).
Dark-deal detection and parked/slipped classification are not implemented
here — see this story's PR description for why.

DoD:
- Starts with a failing test: tests/test_funnel_conversion.py's red commit.
- Read-only connectors: N/A — this endpoint reads this service's own
  crm_records store (synced by SD-13's HubSpot connector), it does not
  call out to any external tool itself.
- No AI arithmetic: app.metrics.funnel.calculate_funnel is plain,
  deterministic Python division — no model call computes these numbers.
- Row-level security test passes: deals are looked up strictly by
  company_id (same pattern as test_kpi_trend.py), proven by
  test_funnel_is_scoped_strictly_by_company_id.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.metrics.funnel import StageFunnel, calculate_funnel
from app.stores.cleaning_rules import get_cleaning_rules
from app.stores.companies import companies_store
from app.stores.crm_records import records_for_company

router = APIRouter()


class FunnelResponse(BaseModel):
    stages: list[StageFunnel]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/metrics/funnel", response_model=FunnelResponse)
async def get_company_funnel(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> FunnelResponse:
    """Deal counts and stage-to-stage conversion rates for one company,
    scoped strictly by company_id — one company's deals are never counted
    in another company's funnel (row-level isolation).
    """
    _require_company(company_id)

    deals = [
        row
        for row in records_for_company(company_id)
        if row.get("record_type") == "deal"
    ]
    stage_map = get_cleaning_rules(company_id).stage_map

    return FunnelResponse(stages=calculate_funnel(deals, stage_map))
