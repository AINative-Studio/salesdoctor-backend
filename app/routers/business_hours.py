"""SD-28: As a sales leader, I want speed to lead against business-hours
SLAs, so that untouched inbound leads stand out.

Endpoints:
- GET /companies/{id}/business-hours   read this company's config
- PUT /companies/{id}/business-hours   replace this company's config

A per-company business-hours config (timezone, work days, work hours) is
a prerequisite for the business-hours-aware SLA calculation the issue
asks for (see app/stores/business_hours.py's module docstring for the
default rationale — 9am-5pm Mon-Fri, since no better default is specified
anywhere in this codebase) — same read/replace shape as
app/routers/cleaning_rules.py (SD-14).
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.stores.business_hours import BusinessHours, get_business_hours, set_business_hours
from app.stores.companies import companies_store

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/business-hours", response_model=BusinessHours)
async def get_company_business_hours(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> BusinessHours:
    _require_company(company_id)
    return get_business_hours(company_id)


@router.put("/companies/{company_id}/business-hours", response_model=BusinessHours)
async def put_company_business_hours(
    company_id: str,
    body: BusinessHours,
    user: dict = Depends(require_ainative_user),
) -> BusinessHours:
    _require_company(company_id)
    # Scoped strictly by company_id so one company's business-hours edits
    # are never reachable through another company's id (row-level
    # isolation).
    return set_business_hours(company_id, body)
