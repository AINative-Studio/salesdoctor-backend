"""SD-14: As a company, I want HubSpot data cleaned by my rules, so that
test and internal rows don't skew the numbers.

Endpoints:
- GET  /companies/{id}/cleaning-rules          read this company's config
- PUT  /companies/{id}/cleaning-rules          replace this company's config
- POST /companies/{id}/cleaning-rules/preview  apply the saved config to a
                                                batch of rows (for the UI
                                                to show "each rule shows
                                                how many rows it removed"
                                                before a real sync runs)

The preview endpoint is not part of the story's two listed endpoints, but
exists to make the third acceptance criterion ("Each rule shows how many
rows it removed") observable end-to-end over HTTP rather than only via the
app.cleaning.rules unit tests — it applies exactly the company's own saved
rules (app/stores/cleaning_rules.py), never a shared default, to whatever
rows are posted to it. A real HubSpot sync (SD-13) applying these rules to
synced rows is future wiring, not this story's scope.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.cleaning.rules import CleaningResult, CleaningRules, apply_cleaning_rules
from app.stores.cleaning_rules import get_cleaning_rules, set_cleaning_rules
from app.stores.companies import companies_store

router = APIRouter()


class PreviewRequest(BaseModel):
    rows: list[dict] = Field(default_factory=list)


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/cleaning-rules", response_model=CleaningRules)
async def get_company_cleaning_rules(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> CleaningRules:
    _require_company(company_id)
    return get_cleaning_rules(company_id)


@router.put("/companies/{company_id}/cleaning-rules", response_model=CleaningRules)
async def put_company_cleaning_rules(
    company_id: str,
    body: CleaningRules,
    user: dict = Depends(require_ainative_user),
) -> CleaningRules:
    _require_company(company_id)
    # Scoped strictly by company_id so one company's rule edits are never
    # reachable through another company's id (row-level isolation).
    return set_cleaning_rules(company_id, body)


@router.post("/companies/{company_id}/cleaning-rules/preview", response_model=CleaningResult)
async def preview_company_cleaning_rules(
    company_id: str,
    body: PreviewRequest,
    user: dict = Depends(require_ainative_user),
) -> CleaningResult:
    _require_company(company_id)
    rules = get_cleaning_rules(company_id)
    return apply_cleaning_rules(body.rows, rules)
