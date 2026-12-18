"""SD-71: As a founder, I want a report template, so that every month has
the same sections.

Endpoints:
- GET /companies/{id}/report-template  read this company's template
- PUT /companies/{id}/report-template  replace this company's template
  (reorder, rename, add, or disable sections)

"Code to reuse" on the SD-71 issue names core's
src/backend/app/api/v1/ledger/reporting.py — read, and confirmed it has
no template/section concept (it's report *instances*, not the reusable
section layout a report is built from). Nothing else in this repo has a
template/section concept either. Build new, following the same
GET-returns-defaults / PUT-replaces-config shape as
app/routers/cleaning_rules.py (SD-14).
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.report_template import ReportTemplate, get_report_template, set_report_template

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/report-template", response_model=ReportTemplate)
async def get_company_report_template(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> ReportTemplate:
    _require_company(company_id)
    return get_report_template(company_id)


@router.put("/companies/{company_id}/report-template", response_model=ReportTemplate)
async def put_company_report_template(
    company_id: str,
    body: ReportTemplate,
    user: dict = Depends(require_ainative_user),
) -> ReportTemplate:
    _require_company(company_id)
    # Scoped strictly by company_id so one company's template edits are
    # never reachable through another company's id (row-level isolation).
    return set_report_template(company_id, body)
