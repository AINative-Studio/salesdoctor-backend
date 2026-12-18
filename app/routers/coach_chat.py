"""SD-89 (narrow slice): As a coach, I want an ask-the-coach chat, so that
I can ask why a number moved.

Acceptance criteria (issue #96):
- Answers cite their sources and use the knowledge graph.
- Nothing is invented.

Endpoint: POST /companies/{id}/coach/messages

Scope: this ships only the KPI-explanation half of the story — see
app/metrics/coach_answers.py's module docstring for the full reasoning on
why the Rulebook-grounded half (depends transitively on SD-41's Paul's-
Rulebook content, which does not exist on this machine) is explicit
follow-up rather than built here. `kpi` is a required field on the
request precisely because there is no Rulebook/NLU layer yet to infer
which KPI a free-text question is about without inventing that mapping;
the caller names the KPI explicitly, same as the existing
`/companies/{id}/kpis/{kpi}/trend` endpoint already requires.

Access model: same member-or-active-investor rule SD-81 already proved
for `app/routers/kpi_trend.py` — a company's own numbers (and therefore
explanations of those numbers) are readable by a current member or a
live invited investor; anyone else fails closed (403). This is a read
endpoint over existing data (it writes nothing), so SD-80b's per-section
investor visibility check is intentionally not layered on here — unlike
kpi_trend, which is addressed by a single `kpi` path segment that SD-80b
can key a toggle on, there is no established per-coach-question section
key yet; narrowing an investor's coach access by data area is explicit
follow-up, not silently added here.

Row-level security: the asked-about KPI's history is looked up strictly
by company_id (app/stores/kpi_history.py), so one company's readings are
never reachable through another company's id even when the same KPI name
is asked about — see tests/test_coach_chat.py's dedicated RLS test.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.metrics.coach_answers import CoachAnswer, explain_kpi_move
from app.stores.companies import companies_store
from app.stores.investors import can_read_company
from app.stores.kpi_history import readings_for_kpi
from app.stores.members import members_store

router = APIRouter()


class AskCoachRequest(BaseModel):
    question: str = Field(min_length=1)
    kpi: str = Field(min_length=1, description="The KPI name this question is about, e.g. 'mrr'")


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_member_or_active_investor(company_id: str, user: dict) -> None:
    """Same access rule as app/routers/kpi_trend.py (SD-81): a current
    member or a live invited investor may ask the coach about this
    company's numbers; anyone else fails closed (403)."""
    roster = members_store.get(company_id, {})
    if not can_read_company(company_id, user["email"], roster):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Not a member of this company or an active invited investor",
        )


@router.post("/companies/{company_id}/coach/messages", response_model=CoachAnswer)
async def ask_coach(
    company_id: str,
    body: AskCoachRequest,
    user: dict = Depends(require_ainative_user),
) -> CoachAnswer:
    """Explain why `body.kpi` moved, grounded strictly in this company's
    own stored KPI readings (AC: 'Answers cite their sources').

    A KPI with fewer than two stored readings gets an explicit refusal
    (`answerable=False`) rather than a fabricated explanation (AC:
    'Nothing is invented') — see app/metrics/coach_answers.py.
    """
    _require_company(company_id)
    _require_member_or_active_investor(company_id, user)

    readings = readings_for_kpi(company_id, body.kpi)
    return explain_kpi_move(body.kpi, readings)
