"""SD-17: As a CEO, I want to paste my weekly report during the
switchover, so that numbers match what we use today.

Endpoints:
- POST /companies/{id}/imports/weekly-report  save a pasted report
- GET  /companies/{id}/imports/weekly-report  list saved reports

This is a manual paste, not a connector sync — there is no external tool
to read from (DoD's "Read-only connectors" item does not apply to this
story; nothing here writes to or reads from an external system). The
numbers are taken exactly as pasted and stored as-is (DoD: "No AI
arithmetic") — this endpoint computes nothing and never recalculates the
figures a human already has.

"Code to reuse" on the SD-17 issue says "None found. Build new." —
confirmed: no scorecard, import, or weekly-report code existed anywhere
in this repo before this change.

SD-19 ("A scorecard with six headline KPIs", GET /companies/{id}/kpis)
is a separate, not-yet-built story. The AC "numbers show on the
scorecard labeled as imported" is satisfied here by the GET endpoint
below, which returns each saved report's numbers tagged
source="imported" — the shape SD-19's scorecard will read from once its
own calculation exists. This story does not reach into SD-19's unbuilt
KPI logic.
"""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.weekly_report_imports import (
    WeeklyReportImport,
    list_imports,
    record_import,
)

router = APIRouter()


class PasteWeeklyReportRequest(BaseModel):
    """Request body for POST /companies/{id}/imports/weekly-report."""

    report_date: date
    numbers: dict[str, float] = Field(..., min_length=1)


class WeeklyReportImportList(BaseModel):
    reports: list[WeeklyReportImport]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.post(
    "/companies/{company_id}/imports/weekly-report",
    response_model=WeeklyReportImport,
    status_code=status.HTTP_201_CREATED,
)
async def paste_weekly_report(
    company_id: str,
    body: PasteWeeklyReportRequest,
    user: dict = Depends(require_ainative_user),
) -> WeeklyReportImport:
    """Save a pasted weekly report with its date (AC: "A pasted report is
    saved with its date"). Scoped strictly by company_id (row-level
    isolation), same pattern as sync_runs (SD-11/SD-12).
    """
    _require_company(company_id)

    report = WeeklyReportImport(
        id=str(uuid.uuid4()),
        report_date=body.report_date,
        numbers=body.numbers,
    )
    record_import(company_id, report)
    return report


@router.get(
    "/companies/{company_id}/imports/weekly-report",
    response_model=WeeklyReportImportList,
)
async def list_weekly_reports(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> WeeklyReportImportList:
    """List every weekly report pasted for this company, each tagged
    source="imported" (AC: "numbers show on the scorecard labeled as
    imported"). Scoped strictly by company_id — one company's imports are
    never reachable through another company's id.
    """
    _require_company(company_id)
    return WeeklyReportImportList(reports=list_imports(company_id))
