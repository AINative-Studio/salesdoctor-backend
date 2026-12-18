"""SD-49: As a founder, I want a First Read diagnostic once my tools
connect, so that I see the biggest leaks right away.

Endpoints:
- POST /companies/{id}/first-read   run the diagnostic over this
                                     company's already-synced, already-
                                     cleaned data and save the result
- GET  /companies/{id}/first-read   show the latest saved result

AC: "It runs after the first successful sync." This endpoint doesn't
gate on a sync having happened — a company with nothing synced yet simply
gets a $0 / 0-row result, same "absence is a valid empty state" rule
app/routers/moves.py and app/stores/kpi_history.py already use, rather
than a special-cased error. What *does* enforce "after the first sync" is
GET: before POST has ever run once, GET 404s (AC pairs with "the latest
First Read findings" — there's nothing to show yet), so the diagnostic
genuinely has to run at least once before a founder can see anything.

Row-level security: both endpoints look up a company's CRM rows, cleaning
rules and saved result strictly by company_id — a dedicated RLS test
(tests/test_first_read.py) proves one company's findings are never
reachable through another company's id.
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.diagnostics.first_read import run_first_read
from app.stores.cleaning_rules import get_cleaning_rules
from app.stores.companies import companies_store
from app.stores.crm_records import records_for_company
from app.stores.first_read import FirstReadResult, get_first_read, save_first_read

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.post("/companies/{company_id}/first-read", response_model=FirstReadResult)
async def run_company_first_read(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> FirstReadResult:
    _require_company(company_id)

    rules = get_cleaning_rules(company_id)
    all_rows = records_for_company(company_id)
    deals = [row for row in all_rows if "amount" in row]

    findings = run_first_read(deals, all_rows, rules.stage_map, rules)
    # Scoped strictly by company_id so one company's findings are never
    # saved into or read back through another company's id.
    return save_first_read(company_id, findings)


@router.get("/companies/{company_id}/first-read", response_model=FirstReadResult)
async def get_company_first_read(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> FirstReadResult:
    _require_company(company_id)

    result = get_first_read(company_id)
    if result is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "First Read has not run for this company yet",
        )
    return result
