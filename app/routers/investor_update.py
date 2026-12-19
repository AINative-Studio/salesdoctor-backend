"""SD-79 (#86): As a founder, I want an investor update skill, so that I
can ask for the update in plain words.

Endpoint:
- POST /companies/{id}/reports/{report_id}/investor-update

See app/stores/investor_update.py's module docstring for the full
narrowed-scope rationale (SD-20's formal source/label model is still
blocked on SD-19 and is not what this story's own AC asks for; "fresh"
and "gaps" are satisfied directly from SD-72's existing per-figure
`source`/`pulled_at`/`value`).

DoD:
- Starts with a failing test: tests/test_investor_update.py's red commit.
- Read-only connectors: this endpoint never calls a connector directly
  -- it reads this company's own already-saved reports_store (SD-72) and
  drafts via the existing chat-completions call (SD-73/74), same as
  app/routers/report_edits.py.
- No AI arithmetic: freshness/gap checks are plain Python; the draft
  itself inherits SD-73/74's existing number-locking enforcement
  unchanged.
- Row-level security test passes: scoped strictly by company_id +
  report_id, same pattern as app/routers/reports.py and
  app/routers/report_edits.py.
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.connectors.chat_completions import ChatCompletionsError
from app.stores.companies import companies_store
from app.stores.investor_update import InvestorUpdate, build_investor_update
from app.stores.reports import get_report

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_report(company_id: str, report_id: str):
    report = get_report(company_id, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return report


@router.post(
    "/companies/{company_id}/reports/{report_id}/investor-update",
    response_model=InvestorUpdate,
    status_code=status.HTTP_201_CREATED,
)
async def post_investor_update(
    company_id: str,
    report_id: str,
    user: dict = Depends(require_ainative_user),
) -> InvestorUpdate:
    """Check this company's own saved report for freshness and gaps,
    then draft the investor update (AC, verbatim: "Asking for a monthly
    update checks that every source is fresh, lists gaps, then drafts
    the report."). Scoped strictly by company_id + report_id -- a
    report id belonging to a different company 404s exactly like
    app/routers/report_edits.py's own lookup.
    """
    _require_company(company_id)
    report = _require_report(company_id, report_id)

    try:
        return await build_investor_update(report)
    except ChatCompletionsError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Drafting service unavailable: {exc}"
        ) from exc
    except ValueError as exc:
        # Same structural number-locking rejection as
        # app/routers/report_edits.py's own 422.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
