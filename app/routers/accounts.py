"""SD-35: As a CS leader, I want an Account Health watch list, so that I
prepare for calls.

Endpoints (docs/api-endpoints.md's "Accounts, moves and alerts" section):
- GET /companies/{id}/accounts              Account health list
- GET /companies/{id}/accounts/{account_id} One account, its risk reasons
                                             and next action

Combines three already-shipped signals rather than computing anything new
(per docs/gap-analysis.md's SD-35 row):
- Risk reasons: app.metrics.churn_risk.calculate_churn_risk (SD-31a),
  read from this company's sync-run history (app/stores/sync_runs.py)
  and setup progress (app/stores/setup_progress.py) — the exact same
  inputs GET /companies/{id}/metrics/churn-risk already reads.
- Key contacts: this company's own member roster (app/stores/members.py,
  SD-05).
- Launch milestones: this company's setup-progress steps, in SD-62/63's
  fixed STEP_ORDER — the same list GET /companies/{id}/setup/wizard
  (SD-62a) already exposes.
- Next action: app.metrics.account_health's deterministic lookup, never
  generated text (DoD: "No AI arithmetic").

In this codebase a company already *is* the account being watched — there
is no separate accounts table, same single-tenant-per-company shape as
app/routers/moves.py and app/routers/alerts.py. So each company has
exactly one watch-list entry, keyed by its own company_id as the
account_id: no new id scheme or store to keep in sync with the company it
describes. GET .../accounts returns that one entry only when it is
actually flagged (AC: "A flagged account always has a reason from real
data" — the reverse holds too, an unflagged company has nothing to
watch); GET .../accounts/{account_id} reads the same entry unconditionally
by id, so a CS leader can still look up an account they already know
about even once it is no longer flagged.

Row-level security: scoped strictly by company_id — one company's risk
data, contacts and milestones are never reachable through another
company's id (same pattern as app/routers/churn_risk.py and
app/routers/launch_velocity.py). An account_id that does not match this
exact company_id 404s, same as an unknown company_id.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.metrics.account_health import (
    AccountHealth,
    AccountHealthList,
    Contact,
    build_account_health,
)
from app.metrics.churn_risk import calculate_churn_risk
from app.stores.companies import companies_store
from app.stores.members import members_store
from app.stores.setup_progress import get_completed_steps
from app.stores.sync_runs import all_runs

router = APIRouter()


def _require_company(company_id: str) -> dict:
    company = companies_store.get(company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _contacts_for(company_id: str) -> list[Contact]:
    roster = members_store.get(company_id, {})
    return [
        Contact(id=m["id"], email=m["email"], role=m["role"])
        for m in roster.values()
    ]


def _build_entry(company_id: str, company: dict) -> AccountHealth:
    sync_runs = all_runs(company_id)
    completed_steps = get_completed_steps(company_id)
    churn_risk = calculate_churn_risk(
        sync_runs, completed_steps, datetime.now(timezone.utc)
    )

    return build_account_health(
        account_id=company_id,
        company_id=company_id,
        company_name=company["name"],
        churn_risk=churn_risk,
        contacts=_contacts_for(company_id),
        completed_steps=completed_steps,
    )


@router.get("/companies/{company_id}/accounts", response_model=AccountHealthList)
async def list_accounts(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> AccountHealthList:
    """This company's Account Health watch list — its own entry, present
    only while actually flagged (AC: 'A flagged account always has a
    reason from real data')."""
    company = _require_company(company_id)

    entry = _build_entry(company_id, company)
    if not entry.reasons:
        return AccountHealthList(accounts=[])

    return AccountHealthList(accounts=[entry])


@router.get(
    "/companies/{company_id}/accounts/{account_id}", response_model=AccountHealth
)
async def get_account(
    company_id: str,
    account_id: str,
    user: dict = Depends(require_ainative_user),
) -> AccountHealth:
    """One account's risk reasons, contacts, launch milestones and next
    action — readable regardless of whether it is currently flagged, so a
    CS leader can look up an account they already know about. Row-level
    security: account_id must match this exact company_id, same as every
    other company-scoped resource in this repo — a mismatched or unknown
    id 404s rather than returning another company's data."""
    company = _require_company(company_id)

    if account_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")

    return _build_entry(company_id, company)
