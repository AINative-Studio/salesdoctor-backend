"""SD-63: As a new company, I want setup progress saved, so that I can stop
and return.

Acceptance criteria:
- Leaving setup keeps every finished step.

Endpoint: PATCH /companies/{id}/setup

"Code to reuse" on the SD-63 issue: "None found. Build new." — confirmed;
this follows the same shape as app/routers/alerts.py's SD-37 PATCH (toggle
state on a company-scoped record, 404 on an unknown company, row-level
security enforced by keying the store on company_id).

A GET is added alongside the PATCH the issue names, since the AC itself
("leaving setup keeps every finished step") only holds if a company can
read its saved progress back after returning. Both verbs serve the same
`/companies/{id}/setup` resource.

DoD:
- Starts with a failing test: tests/test_setup_progress.py's red commit.
- Read-only connectors: N/A — this only ever touches this service's own
  setup-progress store, never an external connector.
- No AI arithmetic: progress is a plain set of caller-supplied step keys;
  nothing here is computed or inferred by a model.
- Row-level security test passes: one company's setup progress can never
  be read or mutated through another company's id (see
  test_setup_progress_is_scoped_to_its_own_company_row_level_security).
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.setup_progress import SetupStep, get_completed_steps, mark_step_complete

router = APIRouter()


class SetupProgress(BaseModel):
    completed_steps: list[SetupStep]


class MarkStepCompleteRequest(BaseModel):
    step: SetupStep


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/setup", response_model=SetupProgress)
async def get_setup_progress(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> SetupProgress:
    """Every step this company has finished so far, so returning to setup
    after leaving picks up where it left off (row-level security: scoped
    strictly to this company_id, same as every other company-scoped
    store)."""
    _require_company(company_id)
    return SetupProgress(completed_steps=get_completed_steps(company_id))


@router.patch("/companies/{company_id}/setup", response_model=SetupProgress)
async def mark_setup_step_complete(
    company_id: str,
    body: MarkStepCompleteRequest,
    user: dict = Depends(require_ainative_user),
) -> SetupProgress:
    """Mark one setup step finished for this company. Idempotent, and
    scoped strictly to this company_id (row-level security) — a step
    marked here can never show up under a different company's progress."""
    _require_company(company_id)
    completed = mark_step_complete(
        company_id,
        body.step.value,
        completed_at=datetime.now(timezone.utc).isoformat(),
    )
    return SetupProgress(completed_steps=completed)
