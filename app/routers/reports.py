"""SD-72: As a founder, I want to build a monthly report from live data,
so that I don't rebuild it by hand.

SD-75 (#82): As a founder, I want to approve one version, so that
nothing goes out unseen — the approval action on top of SD-72's saved
report.

SD-77 (#84, this story): As a founder, I want approved reports kept, so
that I can find them later. AC: "Each approved report and its figures
are stored and downloadable as a spreadsheet."

Endpoints:
- POST /companies/{id}/reports              build and save a new report
- GET  /companies/{id}/reports              list this company's saved reports
- GET  /companies/{id}/reports/{report_id}  one saved report's detail
- POST /companies/{id}/reports/{report_id}/approve   approve this version (SD-75)
- GET  /companies/{id}/reports/{report_id}/download  download the approved version as CSV (SD-77)

"Code to reuse" on the SD-72 issue names core's
src/backend/app/api/v1/ledger/reporting.py (`create_report`/`get_report`)
— read directly (see app/stores/reports.py's module docstring for what
was and wasn't portable from it: the create/list/get-by-id shape is
reused; the actual figure data comes from this repo's own
kpi_history_store, since Ledger's KPI service has no equivalent here).

The SD-75 issue's own "Code to reuse" note names core's *ledger*
signatures service (`src/backend/app/api/v1/ledger/signatures.py`), but
that service only exposes `/{signature_id}/review` + `/{signature_id}/
sign` against an *existing* signature record, and nothing in core ever
calls its `create_signature_record()` over HTTP — there is no reachable
way to create the record that flow needs. core's separate, general-
purpose document e-signature API (`src/backend/app/api/v1/endpoints/
document_signatures.py`, Issue #11740, mounted at `/api/v1/signatures`)
is reachable end-to-end (`POST /signatures` then `POST /signatures/
{reference}/sign`) and is what this story's own "Endpoints" section
actually lists — see app/connectors/document_signatures.py's module
docstring.

The SD-77 issue's "Code to reuse" names core's ledger reporting.py
`download_report` endpoint, flagging its format as unverified. Read
directly (core/src/backend/app/api/v1/ledger/reporting.py) and
confirmed: it returns the report as CSV (`Response(media_type=
"text/csv", ...)` with a `Content-Disposition: attachment` header) —
CSV is itself a spreadsheet format (opens directly in Excel/Sheets/
Numbers), not a gap requiring a new library (e.g. an .xlsx writer) this
repo doesn't depend on. The download endpoint below follows that same
Response/media-type/Content-Disposition shape, built from this
service's own already-saved `Report.figures` (SD-72) rather than a new
number source.

DoD:
- Starts with a failing test: tests/test_reports.py's (SD-72),
  tests/test_report_approval.py's (SD-75) and
  tests/test_report_download.py's (SD-77) red commits.
- Read-only connectors: the GET/POST-report and download endpoints
  never call a connector directly — they read this service's own
  already-saved kpi_history_store (via Report.figures), same as
  kpi_trend.py (SD-22). The approve endpoint is not a BaseConnector-
  style read-only connector at all — it is a write call to core's
  platform e-signature service, which is the AC's own explicit
  requirement ("Approval is recorded with the platform e-signature
  service").
- No AI arithmetic: every figure is a stored reading looked up verbatim
  (app/stores/reports.py's `_build_figure`) — no model call touches a
  report number, including the approval and download flows (no model
  is called at all here).
- Row-level security test passes: reports are created, listed,
  fetched, approved and downloaded strictly by company_id
  (tests/test_reports.py, tests/test_report_approval.py,
  tests/test_report_download.py).
"""
import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.connectors.document_signatures import DocumentSignatureError
from app.stores.companies import companies_store
from app.stores.reports import (
    Report,
    ReportAlreadyApprovedError,
    approve_report,
    create_report,
    get_report,
    list_reports,
)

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


class ApproveReportRequest(BaseModel):
    approver_name: str = Field(
        ..., min_length=1, description="The approving founder's full name, as typed."
    )
    approver_email: str = Field(..., description="The approving founder's email.")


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


@router.get(
    "/companies/{company_id}/reports/{report_id}/download",
    response_model=None,
)
async def get_company_report_download(
    company_id: str,
    report_id: str,
    user: dict = Depends(require_ainative_user),
) -> Response:
    """SD-77: download this report's figures as a CSV spreadsheet (AC:
    "Each approved report and its figures are stored and downloadable
    as a spreadsheet.").

    404s when the report id doesn't exist or belongs to a different
    company — scoped strictly by company_id, same row-level isolation
    as every other endpoint on this router (`get_report` only ever
    looks the report up through this company's own bucket).

    "Each **approved** report" — a report with no recorded approval is
    rejected with 409 before any file is built, same pattern as
    app/routers/report_recipients.py's "only the approved version
    sends" 409 (SD-76), rather than leaving the caller to remember to
    check first.
    """
    _require_company(company_id)

    report = get_report(company_id, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")

    if report.approval is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This report version has not been approved yet",
        )

    content = _report_csv_bytes(report)
    safe_period = "".join(
        c if c.isalnum() or c in ("-", "_") else "_" for c in report.period
    )
    filename = f"report-{safe_period}-{report.id}.csv"

    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _report_csv_bytes(report: Report) -> bytes:
    """This report's own already-saved figures, rendered verbatim as
    CSV rows — no number here is recomputed or touched by a model (DoD:
    "No AI arithmetic"), same figures `_build_figure` already saved on
    this exact report version. A figure with no stored reading shows as
    the literal string "missing" (code-quality.md: "a value that
    couldn't be computed shows as missing, never silently as zero"),
    never a fabricated 0.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["label", "kpi", "value", "source", "pulled_at"])
    for figure in report.figures:
        writer.writerow(
            [
                figure.label,
                figure.kpi,
                "missing" if figure.value is None else figure.value,
                figure.source or "missing",
                figure.pulled_at.isoformat() if figure.pulled_at else "missing",
            ]
        )
    return buffer.getvalue().encode("utf-8")


@router.post(
    "/companies/{company_id}/reports/{report_id}/approve",
    response_model=Report,
)
async def post_company_report_approve(
    company_id: str,
    report_id: str,
    body: ApproveReportRequest,
    user: dict = Depends(require_ainative_user),
) -> Report:
    """SD-75: approve this report version (AC: "Approval is recorded
    with the platform e-signature service, naming the version and
    time.").

    404s when the report id doesn't exist or belongs to a different
    company — scoped strictly by company_id, same row-level isolation
    as every other endpoint on this router: `approve_report` only ever
    looks the report up through this company's own bucket.
    """
    _require_company(company_id)

    try:
        report = await approve_report(
            company_id,
            report_id,
            approver_name=body.approver_name,
            approver_email=body.approver_email,
        )
    except ReportAlreadyApprovedError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except DocumentSignatureError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"e-signature service unavailable: {exc}"
        ) from exc

    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return report
