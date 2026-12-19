"""SD-76: As a founder, I want to send the approved report to my investor
list, so that updates go out on time.

Acceptance criteria:
- Only the approved version sends, through Resend, to the saved list.
- The recipient list can be changed.

Endpoints:
- GET  /companies/{id}/report-recipients            read this company's list
- PUT  /companies/{id}/report-recipients            replace this company's list
- POST /companies/{id}/reports/{report_id}/send     send the approved report

"Code to reuse" on the SD-76 issue names core's ledger reporting.py
`share_report` as possibly covering "send to list." Read directly
(core/src/backend/app/api/v1/ledger/reporting.py) and confirmed it
generates a single shareable *link*, not a managed recipient list — the
gap analysis's own flag on this story is correct. The GET-returns-
defaults / PUT-replaces-config shape below instead follows this repo's
own existing pattern (app/routers/report_template.py, SD-71).

Sending reuses SD-40's existing Resend-backed connector
(app/connectors/email_send.py) exactly as app/jobs/daily_moves_email.py
already does — this endpoint is a write call by the same design note as
that connector's own docstring, not a BaseConnector-style read-only
connector.

AC: "Only the approved version sends." A report with no recorded
approval (app/stores/reports.py's `Report.approval is None`) is
rejected with 409 before any email is sent — enforced here, not left to
the caller to remember, same as reports.py's own
ReportAlreadyApprovedError 409 on re-approval.

A company with no saved recipients yet is rejected with 422 rather than
silently sending to nobody — mirrors code-quality.md's "a value that
couldn't be computed shows as missing, never silently as zero": sending
to zero recipients is not a successful send.

Row-level security: both the recipient list and the report sent are
looked up strictly by company_id — report_recipients.py's
get/set_report_recipients and reports.py's get_report, same pattern as
every other router in this service.
"""
import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, field_validator

from app.auth.ainative_auth import require_ainative_user
from app.connectors import email_send as email_send_client
from app.connectors.email_send import EmailSendError
from app.stores.companies import companies_store
from app.stores.report_recipients import (
    ReportRecipientList,
    get_report_recipients,
    set_report_recipients,
)
from app.stores.reports import get_report

router = APIRouter()

# Same convention as app/routers/investors.py's InviteInvestorRequest --
# plain-str + regex validation rather than pydantic's EmailStr, which
# needs the email-validator package this repo doesn't depend on.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SetReportRecipientsRequest(BaseModel):
    emails: list[str]

    @field_validator("emails")
    @classmethod
    def _validate_emails(cls, value: list[str]) -> list[str]:
        for email in value:
            if not _EMAIL_RE.match(email):
                raise ValueError(f"Not a valid email address: {email!r}")
        return value


class SendReportResponse(BaseModel):
    report_id: str
    sent_to: list[str]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/report-recipients", response_model=ReportRecipientList)
async def get_company_report_recipients(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> ReportRecipientList:
    _require_company(company_id)
    return get_report_recipients(company_id)


@router.put("/companies/{company_id}/report-recipients", response_model=ReportRecipientList)
async def put_company_report_recipients(
    company_id: str,
    body: SetReportRecipientsRequest,
    user: dict = Depends(require_ainative_user),
) -> ReportRecipientList:
    """AC: "The recipient list can be changed." Scoped strictly by
    company_id — never overwrites, nor is reachable through, another
    company's saved list."""
    _require_company(company_id)
    return set_report_recipients(company_id, ReportRecipientList(emails=body.emails))


@router.post(
    "/companies/{company_id}/reports/{report_id}/send",
    response_model=SendReportResponse,
)
async def post_company_report_send(
    company_id: str,
    report_id: str,
    user: dict = Depends(require_ainative_user),
) -> SendReportResponse:
    """AC: "Only the approved version sends, through Resend, to the
    saved list."

    404s when the report id doesn't exist or belongs to a different
    company — scoped strictly by company_id, same row-level isolation
    as every other report endpoint (`get_report` only ever looks the
    report up through this company's own bucket).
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

    recipients = get_report_recipients(company_id)
    if not recipients.emails:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "No recipient list saved for this company",
        )

    subject = f"Investor update — {report.period}"
    html_body = _render_report_html(report)

    sent_to: list[str] = []
    for email in recipients.emails:
        try:
            await email_send_client.send_email(
                to_email=email, subject=subject, html_body=html_body
            )
        except EmailSendError as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, f"email send failed: {exc}"
            ) from exc
        sent_to.append(email)

    return SendReportResponse(report_id=report.id, sent_to=sent_to)


def _render_report_html(report) -> str:
    """The approved report's own saved figures, rendered verbatim — no
    number here is recomputed or touched by a model (DoD: "No AI
    arithmetic"), same figures `_build_figure` already saved on this
    exact report version."""
    rows = []
    for figure in report.figures:
        value = "missing" if figure.value is None else figure.value
        rows.append(f"<li>{figure.label}: {value}</li>")
    return (
        f"<html><body><h1>Investor update — {report.period}</h1>"
        f"<ul>{''.join(rows)}</ul></body></html>"
    )
