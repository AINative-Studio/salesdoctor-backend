"""SD-73 (#80, merged): As a founder, I want the AI to draft the
commentary, so that I only review it.

SD-74 (#81, this story): As a founder, I want to edit the report by
asking, so that changes are quick -- the conversational, multi-turn
layer on top of SD-73's single-shot draft. Both stories share this same
endpoint pair; SD-74 adds no new route, only the conversational-history
and previous-period-comparison behavior inside
app/stores/report_edits.py's `draft_commentary` (see that module's
docstring for what's SD-73's original scope versus SD-74's addition).

Endpoints:
- POST /companies/{id}/reports/{report_id}/edits  draft/revise commentary
- GET  /companies/{id}/reports/{report_id}/edits  list prior turns

"Code to reuse" on both issues names core's existing
`POST /api/v1/chat/completions` endpoint (app/connectors/
chat_completions.py) as the model call. The "never a number" constraint
is enforced structurally in app/stores/report_edits.py (locked
placeholder tokens), not by prompt wording alone -- see that module's
docstring for the full mechanism.

DoD:
- Starts with a failing test: tests/test_report_edits.py's (SD-73) and
  tests/test_report_edit_conversation.py's (SD-74) red commits.
- Read-only connectors: this endpoint never calls a connector directly --
  it reads this service's own already-saved reports_store (SD-72) and
  kpi_history_store (SD-22), and calls core's chat-completions endpoint
  purely for prose, never to fetch or write connector data.
- No AI arithmetic: the model never sees a real figure value, current or
  previous period (see app/stores/report_edits.py's `_build_prompt`) --
  every number in the final commentary is substituted in by this repo's
  own code after the model replies.
- Row-level security test passes: drafts/turns are created, listed, and
  reachable strictly by company_id + report_id
  (tests/test_report_edits.py, tests/test_report_edit_conversation.py).
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.connectors.chat_completions import ChatCompletionsError
from app.stores.companies import companies_store
from app.stores.report_edits import ReportEdit, draft_commentary, list_edits
from app.stores.reports import get_report

router = APIRouter()


class CreateReportEditRequest(BaseModel):
    prompt: str = Field(
        ...,
        description=(
            "Founder instruction for how to change the commentary's "
            "wording, order, or emphasis -- never a number to insert."
        ),
    )


class ReportEditListResponse(BaseModel):
    edits: list[ReportEdit]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_report(company_id: str, report_id: str):
    report = get_report(company_id, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return report


@router.post(
    "/companies/{company_id}/reports/{report_id}/edits",
    response_model=ReportEdit,
    status_code=status.HTTP_201_CREATED,
)
async def post_report_edit(
    company_id: str,
    report_id: str,
    body: CreateReportEditRequest,
    user: dict = Depends(require_ainative_user),
) -> ReportEdit:
    """Draft commentary for this company's own saved report (AC:
    "Commentary drafts from the saved numbers."). Scoped strictly by
    company_id + report_id -- the figures it drafts from only ever come
    from this company's own report, never another company's.
    """
    _require_company(company_id)
    report = _require_report(company_id, report_id)

    try:
        return await draft_commentary(report, body.prompt)
    except ChatCompletionsError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Drafting service unavailable: {exc}"
        ) from exc
    except ValueError as exc:
        # AC: "never a number" -- the model reply failed the structural
        # number-locking check. Refuse rather than serve a draft that
        # might misstate this company's real figures.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get(
    "/companies/{company_id}/reports/{report_id}/edits",
    response_model=ReportEditListResponse,
)
async def get_report_edits(
    company_id: str,
    report_id: str,
    user: dict = Depends(require_ainative_user),
) -> ReportEditListResponse:
    _require_company(company_id)
    _require_report(company_id, report_id)
    return ReportEditListResponse(edits=list_edits(company_id, report_id))
