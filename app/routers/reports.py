"""SD-72: As a founder, I want to build a monthly report from live data,
so that I don't rebuild it by hand.

Endpoints:
- POST /companies/{id}/reports              build and save a new report
- GET  /companies/{id}/reports              list this company's saved reports
- GET  /companies/{id}/reports/{report_id}  one saved report's detail

"Code to reuse" on the SD-72 issue names core's
src/backend/app/api/v1/ledger/reporting.py (`create_report`/`get_report`)
— read directly (see app/stores/reports.py's module docstring for what
was and wasn't portable from it: the create/list/get-by-id shape is
reused; the actual figure data comes from this repo's own
kpi_history_store, since Ledger's KPI service has no equivalent here).

DoD:
- Starts with a failing test: tests/test_reports.py's red commit.
- Read-only connectors: this endpoint never calls a connector directly —
  it reads this service's own already-saved kpi_history_store, same as
  kpi_trend.py (SD-22).
- No AI arithmetic: every figure is a stored reading looked up verbatim
  (app/stores/reports.py's `_build_figure`) — no model call touches a
  report number.
- Row-level security test passes: reports are created, listed, and
  fetched strictly by company_id (tests/test_reports.py).
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.reports import Report, create_report, get_report, list_reports

router = APIRouter()


class CreateReportRequest(BaseModel):
    period: str = Field(..., description="e.g. '2026-12' or 'Q4 2026'")
    kpis: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "KPI name -> display label for each number this report should "
            "carry, e.g. {'mrr': 'Monthly Recurring Revenue'}. A KPI with "
            "no saved reading yet still appears on the report, with its "
            "value/source/pulled_at all missing rather than fabricated."
        ),
    )


class ReportListResponse(BaseModel):
    reports: list[Report]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.post(
    "/companies/{company_id}/reports",
    response_model=Report,
    status_code=status.HTTP_201_CREATED,
)
async def post_company_report(
    company_id: str,
    body: CreateReportRequest,
    user: dict = Depends(require_ainative_user),
) -> Report:
    """Build a report from this company's own saved numbers (AC: "The
    report fills from saved numbers"). Scoped strictly by company_id — the
    figures it builds only ever read this company's own kpi_history_store
    entries, never another company's.
    """
    _require_company(company_id)
    return create_report(company_id, period=body.period, kpis=body.kpis)


@router.get("/companies/{company_id}/reports", response_model=ReportListResponse)
async def get_company_reports(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> ReportListResponse:
    _require_company(company_id)
    return ReportListResponse(reports=list_reports(company_id))


@router.get("/companies/{company_id}/reports/{report_id}", response_model=Report)
async def get_company_report(
    company_id: str,
    report_id: str,
    user: dict = Depends(require_ainative_user),
) -> Report:
    """One saved report's detail. 404s when the report id doesn't exist or
    belongs to a different company — scoped strictly by company_id
    (row-level isolation, same pattern as report_template.py's GET).
    """
    _require_company(company_id)
    report = get_report(company_id, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return report
