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

SD-61: As Paul, I want to see why a rule was quieted, so that I trust
the tuning.

Endpoint: GET /companies/{id}/alert-rules/{rule_id}

Acceptance criteria:
- Each quieted rule shows its vote counts and the change made.

Decision made by Toby (the project owner), not Paul -- flagged for
override if wrong: SD-61 was blocked only on SD-60's "mostly Noise"
threshold definition, which SD-60 has already resolved and merged.
SD-60's list endpoint above already returns each rule's quiet_reason,
so no second decision is needed here. This story adds the single-rule
detail endpoint below, giving a caller a direct way to fetch one rule's
quiet_reason by rule_id (AC uses singular "a rule") rather than fetching
and filtering the whole company list.

DoD:
- Starts with a failing test: tests/test_alert_rule_quiet_reason.py's
  red commit.
- Read-only connectors: N/A -- reads this service's own alert-rules
  store; nothing here calls out to an external connector.
- No AI arithmetic: this endpoint does no computation of its own -- it
  returns the quiet_reason exactly as SD-60's record_rule_vote already
  computed and stored it.
- Row-level security test passes: a rule can only be read through the
  company_id it actually belongs to (see
  test_quiet_reason_detail_is_scoped_to_its_own_company_row_level_security
  in tests/test_alert_rule_quiet_reason.py).
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.stores.alert_rules import AlertRule, get_rule, rules_for_company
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


@router.get(
    "/companies/{company_id}/alert-rules/{rule_id}", response_model=AlertRule
)
async def get_alert_rule(
    company_id: str,
    rule_id: str,
    user: dict = Depends(require_ainative_user),
) -> AlertRule:
    """One alert rule for this company, including its quiet_reason when
    it has been quieted (SD-61 AC: "Each quieted rule shows its vote
    counts and the change made"). Scoped strictly by company_id
    (row-level security): a rule belonging to another company 404s here,
    even if the rule_id itself is valid for that other company.
    """
    _require_company(company_id)
    rule = get_rule(company_id, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert rule not found")
    return rule
