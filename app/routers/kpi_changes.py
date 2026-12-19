"""SD-23: As a user, I want weekly changes on every KPI, so that I see
what improved or slipped.

Endpoint: GET /companies/{id}/kpis/changes

"Code to reuse" on the issue names smb-dash's
src/lib/kpi/deltaUtils.ts (getDeltaDirection, formatDeltaPercent,
formatDeltaAbsolute). Confirmed by checking directly: no smb-dash/
directory exists anywhere in this backend checkout, so there is no TS
file here to literally port. The one piece of that note that is a real,
portable rule either way — "no change not zero" — is exactly the
missing-shaped-state rule app/routers/kpi_trend.py (SD-22) already
established for its own `comparison: Comparison | None` field
(code-quality.md: "a value that couldn't be computed shows as missing,
never silently as zero"). This story reuses that rule, and that
endpoint's auth/visibility helpers, applied across every KPI a company
has history for instead of one KPI at a time.

No multi-week KPI history table or headline-KPI registry exists outside
app/stores/kpi_history.py (SD-22) — see that module's docstring — so
this endpoint reads that same store (via the new `kpi_names_for_company`
added alongside this story) rather than inventing a parallel one.

DoD:
- Starts with a failing test: tests/test_kpi_changes.py's red commit.
- Read-only connectors: N/A — this endpoint only reads this service's
  own kpi_history_store; nothing here calls out to or writes back to a
  connector.
- No AI arithmetic: `_build_change` is plain, deterministic Python —
  no model call computes or touches these numbers.
- Row-level security test passes: KPI names and readings are looked up
  strictly by company_id, and a dedicated test (same pattern as
  test_kpi_trend.py's) proves company A's KPI history is unreachable
  through company B's id.

Auth/visibility: reuses kpi_trend.py's `_require_company` and
`_require_member_or_active_investor` verbatim — same SD-81 behavior
(only a member or an active invited investor may read a company's
numbers at all). Section visibility (SD-80b) is checked with
`_is_section_visible_to_caller` below rather than kpi_trend.py's
`_require_section_visible_to_investor`: that helper raises 403 for one
named KPI, which is right for a single-KPI endpoint but wrong here — an
investor whose owner has restricted some sections may still be
legitimately sharing others, so this is a per-KPI filter predicate, not
an all-or-nothing request-level guard. Same underlying rule and the
same member exemption either way (`app.stores.investors.is_section_visible`,
re-checked on every call, never cached from invite or toggle time).
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.routers.kpi_trend import (
    _require_company,
    _require_member_or_active_investor,
)
from app.stores.investors import is_active_investor, is_section_visible
from app.stores.kpi_history import kpi_names_for_company, readings_for_kpi
from app.stores.members import members_store

router = APIRouter()


class KpiChange(BaseModel):
    """One KPI's change since the immediately preceding recorded week.

    `direction` is one of "up", "down", "flat" (a real comparison against
    a prior week, which happened to be unchanged), or "no_change" (no
    prior week exists at all to compare against — AC: "A first week
    shows no change and not zero"). "flat" and "no_change" are
    deliberately distinct values: one is a computed zero-delta, the
    other is a missing comparison, and the two must never be conflated.
    """

    kpi: str
    direction: str
    current_value: float
    previous_value: float | None
    absolute_delta: float | None
    percent_delta: float | None


class KpiChangesResponse(BaseModel):
    kpis: list[KpiChange]


def _is_section_visible_to_caller(company_id: str, kpi: str, user: dict) -> bool:
    """Per-KPI narrowing for an investor whose owner has restricted
    `visible_sections` (SD-80b). A company member is always exempt —
    section toggles narrow what an *investor* sees, never a member's own
    full access, same exemption kpi_trend.py's single-KPI version makes.
    An investor with no restriction set (`visible_sections is None`, the
    SD-80a/81 default) keeps reading every KPI, same as before SD-80b.
    """
    roster = members_store.get(company_id, {})
    if any(m["email"] == user["email"] for m in roster.values()):
        return True
    if not is_active_investor(company_id, user["email"]):
        return True
    return is_section_visible(company_id, user["email"], kpi)


def _build_change(kpi: str, company_id: str) -> KpiChange:
    """One KPI's up/down/flat/no_change state from this company's stored
    readings. Reads the latest two readings only — the most recent
    actual comparison this company has, never an average or an invented
    interpolation (same discipline as reports.py's `_build_figure`).
    """
    readings = readings_for_kpi(company_id, kpi)
    current = readings[-1]

    if len(readings) < 2:
        return KpiChange(
            kpi=kpi,
            direction="no_change",
            current_value=current.value,
            previous_value=None,
            absolute_delta=None,
            percent_delta=None,
        )

    previous = readings[-2]
    absolute = current.value - previous.value
    percent = (
        (absolute / abs(previous.value)) * 100 if previous.value != 0 else None
    )
    if absolute > 0:
        direction = "up"
    elif absolute < 0:
        direction = "down"
    else:
        direction = "flat"

    return KpiChange(
        kpi=kpi,
        direction=direction,
        current_value=current.value,
        previous_value=previous.value,
        absolute_delta=absolute,
        percent_delta=percent,
    )


@router.get("/companies/{company_id}/kpis/changes", response_model=KpiChangesResponse)
async def get_kpi_changes(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> KpiChangesResponse:
    """Every KPI this company has recorded history for, each marked with
    its change since the immediately preceding recorded week (AC: "weekly
    changes on every KPI ... up or down"). A KPI with only one recorded
    week shows the distinct "no_change" state rather than a fabricated
    zero-change (AC: "A first week shows no change and not zero";
    code-quality.md: "a value that couldn't be computed shows as missing,
    never silently as zero").
    """
    _require_company(company_id)
    _require_member_or_active_investor(company_id, user)

    changes = [
        _build_change(kpi, company_id)
        for kpi in kpi_names_for_company(company_id)
        if _is_section_visible_to_caller(company_id, kpi, user)
    ]
    return KpiChangesResponse(kpis=changes)
