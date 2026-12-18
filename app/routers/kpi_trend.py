"""SD-22: As a user, I want to click a KPI and see its trend, so that I
understand how it moved.

Endpoint: GET /companies/{id}/kpis/{kpi}/trend

"Code to reuse" on the SD-22 issue names smb-dash's
`src/hooks/useTrends.ts`, `KPICard.tsx`/`ComparisonTooltip.tsx`, and
`src/lib/kpi/comparison.ts` (`getComparisonPeriod`). Verified by reading
each file directly (not taken on the issue's word):

- `useTrends.ts` and the two components are React/TSX — a frontend hook
  and presentation components with no Python equivalent to adapt. The
  AC's "the chart uses the adapted smb-dash trend component" is a
  frontend-repo concern; this backend's job is only to supply the series
  and comparison numbers that component will read from this endpoint.
- `comparison.ts`'s date/delta math (`getComparisonPeriod`,
  `calculateDelta`) is real, portable logic. It is ported below as
  `_calculate_delta` — same shape (absolute + percent, percent is None
  when the previous value is 0, never a divide-by-zero or a fabricated
  number).

No multi-week KPI history table existed anywhere in this repo before
this change (confirmed: no "kpi" hits anywhere in app/ pre-SD-22) — see
app/stores/kpi_history.py's module docstring for why this ships its own
narrow history store rather than blocking on SD-19.

DoD:
- Starts with a failing test: tests/test_kpi_trend.py's red commit.
- Read-only connectors: N/A — this endpoint reads this service's own
  history store, not an external tool; nothing here calls out to or
  writes back to a connector.
- No AI arithmetic: `_calculate_delta` is plain, deterministic Python —
  no model call computes or touches these numbers.
- Row-level security test passes: readings are looked up strictly by
  company_id, and a dedicated test (row-level security, same pattern as
  test_members.py) proves company A's history is unreachable via company
  B's id.

SD-81 addendum: this endpoint was previously gated only by
`require_ainative_user` — ANY authenticated AINative user could read ANY
company's numbers by id, member or not. SD-81 ("As Paul, I want
read-only access to AINative Lab, so that I can see how investor sharing
works") exercises SD-80a's invite/revoke model (issue #88's "Code to
reuse": "no separate endpoint") against this real read path and closes
that gap: only a current company member or a live invited investor (per
`app.stores.investors.can_read_company`) may read this endpoint; anyone
else gets 403. See tests/test_kpi_trend_investor_access.py. The other
"numbers" endpoints (metrics/funnel, metrics/enterprise-outliers) are
not touched here — that is explicit follow-up, not silently absorbed
into this story.

SD-80b addendum: a live invited investor's read of one specific `kpi`
(the data-area key SD-80b's owner-facing PATCH toggles, per
app/routers/investors.py) is now also checked against that investor's
current `visible_sections` — `app.stores.investors.is_section_visible`,
re-checked on every call, never cached from invite or toggle time. A
company member (owner included) is explicitly exempt from this check:
section toggles narrow what an *investor* sees, never a member's own
full access (tests/test_investor_section_visibility.py). An investor
with no restriction set yet (`visible_sections is None`, SD-80a/81's
unchanged default) keeps reading every KPI, same as before this story.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.investors import can_read_company, is_active_investor, is_section_visible
from app.stores.kpi_history import KpiReading, readings_for_kpi
from app.stores.members import members_store

router = APIRouter()


class Comparison(BaseModel):
    """Current reading vs. the immediately preceding one. Ported from
    smb-dash's `calculateDelta` (src/lib/kpi/comparison.ts): percent is
    None (never 0 or a crash) when there is nothing to divide by.
    """

    current_value: float
    previous_value: float
    absolute_delta: float
    percent_delta: float | None


class TrendResponse(BaseModel):
    kpi: str
    readings: list[KpiReading]
    comparison: Comparison | None


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_member_or_active_investor(company_id: str, user: dict) -> None:
    """SD-81: a current member or a live invited investor may read this
    company's numbers; anyone else fails closed (403) — including an
    otherwise-authenticated AINative user who is neither, and an
    investor who has since been revoked (checked live, not cached)."""
    roster = members_store.get(company_id, {})
    if not can_read_company(company_id, user["email"], roster):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Not a member of this company or an active invited investor",
        )


def _require_section_visible_to_investor(company_id: str, kpi: str, user: dict) -> None:
    """SD-80b: narrows an already-granted investor read to only the
    data-area keys their owner currently has toggled on. A company
    member is exempt — this never restricts a member's own full access,
    only an outside investor's. Only reachable after
    `_require_member_or_active_investor` has already confirmed the
    caller is a live investor or a member, so "not a member" here always
    means "is the live investor" and is safe to check."""
    roster = members_store.get(company_id, {})
    if any(m["email"] == user["email"] for m in roster.values()):
        return
    if not is_active_investor(company_id, user["email"]):
        return
    if not is_section_visible(company_id, user["email"], kpi):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This data area is not currently shared with you",
        )


def _calculate_delta(current: float, previous: float) -> Comparison:
    """Port of smb-dash's `calculateDelta` (src/lib/kpi/comparison.ts):
    absolute difference plus a percent change that is None, never a
    divide-by-zero or a silently-wrong 0, when `previous` is 0.
    """
    absolute = current - previous
    percent = ((current - previous) / abs(previous)) * 100 if previous != 0 else None
    return Comparison(
        current_value=current,
        previous_value=previous,
        absolute_delta=absolute,
        percent_delta=percent,
    )


@router.get("/companies/{company_id}/kpis/{kpi}/trend", response_model=TrendResponse)
async def get_kpi_trend(
    company_id: str,
    kpi: str,
    user: dict = Depends(require_ainative_user),
) -> TrendResponse:
    """Every stored multi-week reading for one KPI (AC: "A modal shows
    multi-week readings for that KPI"), plus the latest-vs-previous
    comparison. Scoped strictly by company_id — one company's KPI history
    is never reachable through another company's id (row-level security).

    A KPI with fewer than two readings has nothing to compare against:
    `comparison` is None rather than a fabricated zero-change (code-
    quality.md: "a value that couldn't be computed shows as missing,
    never silently as zero").
    """
    _require_company(company_id)
    _require_member_or_active_investor(company_id, user)
    _require_section_visible_to_investor(company_id, kpi, user)

    readings = readings_for_kpi(company_id, kpi)
    comparison = None
    if len(readings) >= 2:
        comparison = _calculate_delta(readings[-1].value, readings[-2].value)

    return TrendResponse(kpi=kpi, readings=readings, comparison=comparison)
