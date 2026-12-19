"""SD-19: As a CEO, I want a scorecard with six headline KPIs, so that I
see how the company is doing.

Endpoint: GET /companies/{id}/kpis

Acceptance criteria:
- Each KPI shows its value, goal, change and status.
- A missing source shows as missing and not as zero.

This router is the foundation for five later, separate stories that each
add one more field's real content without changing this response's
shape:
- SD-20 (source + pulled-time + verified/watch/corrected/missing label)
- SD-21 (role views over this same data)
- SD-23 (weekly change, properly computed against a captured prior week)
- SD-24 (set/change a goal, and a real status computed from it)
- SD-25 (CSV/PDF export of this scorecard)

SD-20 is built here now (source + pulled-time + verified/watch/
corrected/missing label — see app/metrics/kpi_freshness.py for the full
four-state rationale). The remaining four are not built here (see issue
#21 and this story's PR description) — this endpoint still ships
`goal=None` and `status="unknown"` for every KPI today, since no
goal-setting endpoint exists yet (SD-24) and fabricating either would be
exactly the kind of invented number code-quality.md's "never silently as
zero" rule forbids applied to a different field. `change` is computed
opportunistically from app/stores/kpi_history.py's existing SD-22 store
— this call records today's reading there (append-only, same convention
as every other store in this repo) and diffs it against the immediately
preceding stored reading, so `change` already has real content on a
company's second and later calls, without this story needing to build
SD-23's own week-boundary logic.

`source_status` is a new, separate field from SD-24's `status`
(goal-based on_track/behind/unknown) — the two answer different
questions ("can I trust this number's freshness" vs. "are we hitting
goal"), so neither story's contract can break the other's by sharing a
field name.

Row-level security: every KPI is computed strictly from this company's
own synced rows (app/stores/crm_records.py, scoped by company_id), this
company's own KPI history (app/stores/kpi_history.py, scoped by
(company_id, kpi)), this company's own sync runs
(app/stores/sync_runs.py, scoped by (company_id, tool)) and this
company's own pasted weekly reports
(app/stores/weekly_report_imports.py, scoped by company_id) — one
company's numbers are never reachable through another company's id
(same pattern as app/routers/metrics_retention.py and
app/routers/kpi_trend.py).
"""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.metrics.headline_kpis import HeadlineKpiValue, calculate_headline_kpis
from app.metrics.kpi_freshness import classify_freshness
from app.stores.companies import companies_store
from app.stores.crm_records import records_for_company
from app.stores.kpi_history import record_reading, readings_for_kpi
from app.stores.kpis import goal_for
from app.stores.sync_runs import latest_run
from app.stores.weekly_report_imports import list_imports

router = APIRouter()


class Kpi(BaseModel):
    """One headline KPI's full scorecard shape (AC: "value, goal,
    change and status", plus SD-20's "source, pulled-at and
    verified/watch/corrected/missing label"). `goal` and `change` are
    None whenever nothing has been set/captured yet — never a
    fabricated number — and `status` is "unknown" whenever there is no
    goal to compute it against. `pulled_at` is None whenever this value
    cannot honestly be dated (missing, or a value with no sync ever
    recorded for its source)."""

    kpi: str
    value: float | None
    goal: float | None
    change: float | None
    status: str
    source: str
    label: str
    missing_reason: str | None = None
    pulled_at: datetime | None = None
    source_status: str


class ScorecardResponse(BaseModel):
    kpis: list[Kpi]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _compute_status(value: float | None, goal: float | None) -> str:
    """Status is calculated in code from value vs goal (SD-24's own AC
    wording) — but SD-24 hasn't landed a way to set a goal yet, so there
    is nothing to compute against today. "unknown" is a real, explicit
    status rather than an omitted field or a guessed "on_track"."""
    if value is None or goal is None:
        return "unknown"
    if value >= goal:
        return "on_track"
    return "behind"


def _record_and_diff(company_id: str, kpi: HeadlineKpiValue, as_of: date) -> float | None:
    """Append today's reading to the SD-22 history store (never
    overwrites a prior week — same append-only rule every store in this
    repo follows), then diff it against the immediately preceding stored
    reading. A KPI with a missing value is never recorded (nothing real
    to append), and a first-ever reading has nothing to diff against —
    both cases return None, not a fabricated 0 change.
    """
    if kpi.value is None:
        return None

    existing = readings_for_kpi(company_id, kpi.kpi)
    previous_value = existing[-1].value if existing else None

    record_reading(company_id, kpi.kpi, as_of, kpi.value)

    if previous_value is None:
        return None
    return round(kpi.value - previous_value, 2)


@router.get("/companies/{company_id}/kpis", response_model=ScorecardResponse)
async def get_scorecard(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> ScorecardResponse:
    """The six headline KPIs for one company (AC: "a scorecard with six
    headline KPIs"). Scoped strictly by company_id — never reachable
    through another company's id (row-level security).
    """
    _require_company(company_id)

    now = datetime.now(timezone.utc)
    today = now.date()

    subscriptions = [
        row for row in records_for_company(company_id, tool="stripe")
        if row.get("record_type") == "subscription"
    ]
    charges = [
        row for row in records_for_company(company_id, tool="stripe")
        if row.get("record_type") == "revenue"
    ]
    deals = [
        row for row in records_for_company(company_id, tool="hubspot")
        if row.get("record_type") == "deal"
    ]
    leads = [
        row for row in records_for_company(company_id, tool="hubspot")
        if row.get("record_type") == "lead"
    ]

    headline_values = calculate_headline_kpis(subscriptions, charges, deals, leads, as_of=now)

    imports = list_imports(company_id)

    kpis = []
    for headline in headline_values:
        goal = goal_for(company_id, headline.kpi)
        change = _record_and_diff(company_id, headline, today)
        freshness = classify_freshness(
            headline,
            latest_sync=latest_run(company_id, headline.source),
            imports=imports,
            now=now,
        )
        kpis.append(
            Kpi(
                kpi=headline.kpi,
                value=headline.value,
                goal=goal,
                change=change,
                status=_compute_status(headline.value, goal),
                source=headline.source,
                label=headline.label,
                missing_reason=headline.missing_reason,
                pulled_at=freshness.pulled_at,
                source_status=freshness.source_status,
            )
        )

    return ScorecardResponse(kpis=kpis)
