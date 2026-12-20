"""SD-51: As a founder, I want to choose five or six headline KPIs, so
that the scorecard shows what we track.

Acceptance criteria:
- Five or six KPIs can be picked from the available set.
- The scorecard shows the chosen ones with their goals.

Endpoint: PUT /companies/{id}/headline-kpis

Scope note (read this before changing anything here): "the available
set" is ambiguous on its face in the issue text alone -- it could mean a
brand-new, larger metrics catalog, or the existing fixed six KPIs SD-19
already computes (app/metrics/headline_kpis.HEADLINE_KPIS: mrr,
new_revenue, active_customers, open_pipeline_value, new_leads, grr).
This story scopes strictly to that existing six, the same way
app/metrics/role_views.py (SD-21) faced this identical ambiguity and
explicitly chose to scope to HEADLINE_KPIS rather than inventing a
broader catalog nothing in this repo computes -- see that module's own
docstring, which flags its choice "for override" the same way this one
does. "Choose five or six" here means: pick 5 of HEADLINE_KPIS's 6 keys
(drop exactly one), or keep all 6. No new metric calculation is added by
this story, and no other app/metrics/*.py module (account_health,
churn_risk, funnel, retention, etc.) becomes a selectable KPI here --
those stay out of scope until a future story explicitly enumerates a
larger catalog.

This router adds the one thing SD-19/SD-21 did not need yet: a per
-company *selection* over the fixed six, stored in
app/stores/headline_kpi_selection.py (new store, same in-process dict
pattern as app/stores/kpis.py and app/stores/kpi_history.py). The
existing GET /companies/{id}/kpis scorecard endpoint
(app/routers/kpis.py) is updated to filter its already-computed six-KPI
payload down to this company's selection -- a pure filter-by-key over
`_build_scorecard`'s output, structurally identical to how
app/metrics/role_views.py's `get_metrics_by_category` filters that same
payload for SD-21's role views: "filtering a list by a fixed key never
mutates an element." No KPI value, goal, change or status is
recalculated by this story; the scorecard filter only changes which KPIs
are returned, exactly the precedent SD-21 already set and documented.

DoD:
- Starts with a failing test: tests/test_headline_kpi_selection.py's red
  commit.
- Read-only connectors: N/A -- this endpoint only reads/writes this
  service's own in-process stores; nothing here calls out to or writes
  back to an external connector.
- No AI arithmetic: this story computes nothing -- it only records which
  of HEADLINE_KPIS's keys to show, and filters the existing scorecard
  list by that key, the same no-recompute filter SD-21 already proved
  out.
- Row-level security test passes: a selection is scoped strictly by
  company_id and gated on company membership, same fail-closed pattern
  as app/routers/kpi_goals.py's `_require_company_member` -- a
  non-member gets 403, and one company's selection is never reachable
  via, nor settable through, another company's id.
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, field_validator

from app.auth.ainative_auth import require_ainative_user
from app.metrics.headline_kpis import HEADLINE_KPIS
from app.stores.companies import companies_store
from app.stores.headline_kpi_selection import selected_kpis_for, set_selected_kpis
from app.stores.members import members_store

router = APIRouter()

_MIN_SELECTED = 5
_MAX_SELECTED = 6


class SetHeadlineKpisRequest(BaseModel):
    """Only a list of KPI keys can be set through this endpoint (AC:
    "Five or six KPIs can be picked from the available set"). Count and
    membership in HEADLINE_KPIS are both validated here, at the request
    boundary, so an invalid request never reaches the store -- a 422,
    not a 500 or a silently-clamped selection.
    """

    kpis: List[str]

    @field_validator("kpis")
    @classmethod
    def _count_is_five_or_six(cls, value: List[str]) -> List[str]:
        if not (_MIN_SELECTED <= len(value) <= _MAX_SELECTED):
            raise ValueError(
                f"Exactly {_MIN_SELECTED} or {_MAX_SELECTED} KPI keys must be "
                "chosen, not " + str(len(value))
            )
        return value

    @field_validator("kpis")
    @classmethod
    def _every_key_is_a_real_headline_kpi(cls, value: List[str]) -> List[str]:
        unknown = sorted(set(value) - set(HEADLINE_KPIS))
        if unknown:
            raise ValueError(
                f"Unknown headline KPI key(s): {', '.join(unknown)}. "
                f"Must be chosen from {', '.join(HEADLINE_KPIS)}."
            )
        return value


class HeadlineKpiSelectionResponse(BaseModel):
    kpis: List[str]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_company_member(company_id: str, user: dict) -> None:
    """Only a member of this company may choose its headline KPIs.
    Fails closed (403) for anyone else, including an otherwise
    -authenticated AINative user who simply isn't on this company --
    same pattern as app/routers/kpi_goals.py's `_require_company_member`.
    """
    roster = members_store.get(company_id, {})
    if not any(m["user_id"] == user["user_id"] for m in roster.values()):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Not a member of this company"
        )


@router.put("/companies/{company_id}/headline-kpis", response_model=HeadlineKpiSelectionResponse)
async def set_headline_kpis(
    company_id: str,
    body: SetHeadlineKpisRequest,
    user: dict = Depends(require_ainative_user),
) -> HeadlineKpiSelectionResponse:
    """Choose which five or six of HEADLINE_KPIS's six keys this
    company's scorecard shows (AC: "Five or six KPIs can be picked from
    the available set" -- this always replaces any previous selection,
    same replace-not-append convention as SD-24's `set_goal`). Returns
    the selection in HEADLINE_KPIS's own fixed display order, regardless
    of the order submitted, so this response always matches the order
    GET /companies/{id}/kpis will show them in.
    """
    _require_company(company_id)
    _require_company_member(company_id, user)

    set_selected_kpis(company_id, body.kpis)

    return HeadlineKpiSelectionResponse(kpis=selected_kpis_for(company_id))
