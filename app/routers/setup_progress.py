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

---

SD-62a: As a new company, I want a guided setup flow with clear steps, so
that I know what's left before I'm live. The foundational half of the
proposed SD-62 split (docs/gap-analysis.md -> Proposed splits): the wizard
*shell* only. SD-62b ("Wire each setup step to its dependency" — actually
calling SD-49/50/51 etc. from each step) is an explicit, noted follow-up,
not built here.

Acceptance criteria (SD-62a only):
- A wizard shows the ordered steps (connect tools, First Read, three
  changes, KPIs, monitoring) with current position and completion state.
- Navigating between completed steps doesn't lose progress.
- The shell itself has no dependency on any individual step's data being
  ready.

Endpoint: GET /companies/{id}/setup/wizard

"Code to reuse": this is a pure read-side composition over SD-63's
existing setup_progress_store/STEP_ORDER — no new persistence, and no
per-step side effects, so it has no dependency on any individual step's
backing logic. "Navigating between completed steps doesn't lose progress"
holds for free here: this endpoint never mutates the store, it only reads
back what PATCH /companies/{id}/setup already persisted, the same
property test_setup_progress.py already proves for that store.

DoD:
- Starts with a failing test: tests/test_setup_wizard.py's red commit.
- Read-only connectors: N/A — no external connector is touched.
- No AI arithmetic: "current step" is a plain first-incomplete-in-order
  lookup; nothing here is computed or inferred by a model.
- Row-level security test passes: one company's wizard view can never
  reflect another company's completed steps (see
  test_wizard_is_scoped_to_its_own_company_row_level_security in
  tests/test_setup_wizard.py).
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.setup_progress import (
    STEP_ORDER,
    SetupStep,
    get_completed_steps,
    mark_step_complete,
)

router = APIRouter()


class SetupProgress(BaseModel):
    completed_steps: list[SetupStep]


class MarkStepCompleteRequest(BaseModel):
    step: SetupStep


class WizardStep(BaseModel):
    step: SetupStep
    completed: bool


class SetupWizard(BaseModel):
    steps: list[WizardStep]
    current_step: SetupStep | None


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


@router.get("/companies/{company_id}/setup/wizard", response_model=SetupWizard)
async def get_setup_wizard(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> SetupWizard:
    """SD-62a: the guided-setup wizard shell — every step in its fixed
    order with this company's completion state, plus the current step
    (the first incomplete one, or None once every step is done).

    Pure read composition over SD-63's store: no step's own backing logic
    (connect-tools, First Read/SD-49, three changes/SD-50, KPIs/SD-51, or
    monitoring) is called here — that wiring is SD-62b. Row-level
    security: scoped strictly to this company_id, same as
    get_setup_progress above.
    """
    _require_company(company_id)
    completed = set(get_completed_steps(company_id))
    steps = [
        WizardStep(step=SetupStep(step), completed=step in completed)
        for step in STEP_ORDER
    ]
    current_step = next((step for step in STEP_ORDER if step not in completed), None)
    return SetupWizard(
        steps=steps,
        current_step=SetupStep(current_step) if current_step else None,
    )
