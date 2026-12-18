"""SD-53: As a founder, I want a help offer next to a real gap, so that I
know where AINative can help.

Endpoint: GET /companies/{id}/help-offers

Acceptance criteria:
- An offer appears beside a missing connector, a data gap or a coach
  finding.
- It names the specific gap and never shows when the gap is not real.

See app/stores/help_offers.py's module docstring for what each of the
three gap types reuses and why the coach-finding detector returns no
offers today (no coach-finding producer story has landed in this repo).

DoD:
- Starts with a failing test: tests/test_help_offers.py's red commit.
- Read-only connectors: the missing-connector detector only ever calls
  test_connection() — never fetch_rows()/sync() — and the report-gap
  detector only reads this company's own already-saved reports_store;
  nothing here writes to a connector or fabricates a report.
- No AI arithmetic: every offer comes from a plain, deterministic check
  against already-computed/already-saved data (a connector's real
  test_connection() result, or a report figure's already-None value) —
  no model call decides whether an offer appears.
- Row-level security test passes: help offers are built strictly from
  this company's own connector credentials and this company's own saved
  reports (see app/stores/help_offers.py's detectors), proven by
  tests/test_help_offers.py's row-level-security test.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.help_offers import HelpOffer, detect_help_offers

router = APIRouter()


class HelpOffersResponse(BaseModel):
    offers: list[HelpOffer]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/help-offers", response_model=HelpOffersResponse)
async def get_help_offers(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> HelpOffersResponse:
    """This company's current, real help offers (AC: "An offer appears
    beside a missing connector, a data gap or a coach finding" / "never
    shows when the gap is not real"). Scoped strictly by company_id —
    never reachable via another company's id (row-level security).
    """
    _require_company(company_id)

    offers = await detect_help_offers(company_id)
    return HelpOffersResponse(offers=offers)
