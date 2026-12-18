"""SD-60: As a founder, I want rules that people keep marking Noise to
fire less, so that alerts stay useful.

Endpoint: GET /companies/{id}/alert-rules

Acceptance criteria:
- A rule with mostly Noise votes fires less for that company.
- The change and its reason are visible.

See app/stores/alert_rules.py's module docstring for the quieting
decision (Toby's explicit vote-count/ratio thresholds) and mechanism
(doubling cooldown_minutes). This router only ever exposes the read side
of that store, company-scoped.

DoD:
- Starts with a failing test: tests/test_alert_rules.py's red commit.
- Read-only connectors: N/A -- this endpoint reads this service's own
  alert-rules store; nothing here calls out to an external connector.
- No AI arithmetic: quieting is computed in app/stores/alert_rules.py by
  a plain, deterministic comparison against Toby's explicit thresholds.
- Row-level security test passes: a rule can only be read through the
  company_id it actually belongs to (see
  test_quieting_is_scoped_to_its_own_company_row_level_security).
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.stores.alert_rules import AlertRule, rules_for_company
from app.stores.companies import companies_store

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/alert-rules", response_model=list[AlertRule])
async def list_alert_rules(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> list[AlertRule]:
    """Every alert rule for this company, including whether it has been
    quieted and why (AC: "The change and its reason are visible").
    Scoped strictly by company_id (row-level security): a rule belonging
    to another company is never returned here.
    """
    _require_company(company_id)
    return rules_for_company(company_id)
