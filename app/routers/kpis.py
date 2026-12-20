"""SD-19: As a CEO, I want a scorecard with six headline KPIs, so that I
see how the company is doing.

Endpoint: GET /companies/{id}/kpis

Acceptance criteria:
- Each KPI shows its value, goal, change and status.
- A missing source shows as missing and not as zero.

This router is the foundation for five later, separate stories that each
add one more field's real content without changing this response's
shape:
- SD-20 (source + pulled-time + verified/watch/corrected/missing label
  -- now built)
- SD-21 (role views over this same data -- now built: an optional
  `role` query param filters the six KPIs down to one of four role
  views via app/metrics/role_views.py, never recomputing any value)
- SD-23 (weekly change, properly computed against a captured prior week)
- SD-24 (set/change a goal, and a real status computed from it)
- SD-25 (CSV/PDF export of this scorecard, this story)

SD-20 and SD-21 are both built here now. SD-20 adds source + pulled-time
+ verified/watch/corrected/missing label — see
app/metrics/kpi_freshness.py for the full four-state rationale. SD-21
adds an optional `role` query param that filters the six KPIs down to
one of four role views via app/metrics/role_views.py, applied in
`get_scorecard` after `_build_scorecard` has fully computed the payload
(including SD-20's freshness fields), so it never recomputes or drops
any field from a KPI it keeps -- and, since it is applied only in
`get_scorecard` and never inside `_build_scorecard` itself, SD-25's
export endpoint below always renders the full six-KPI scorecard
regardless of role, which is the correct behavior for a shared export.
The remaining three are not built here (see issue #21 and this story's
PR description) — this endpoint still ships `goal=None` and
`status="unknown"` for every KPI today, since no goal-setting endpoint
exists yet (SD-24) and fabricating either would be exactly the kind of
invented number code-quality.md's "never silently as zero" rule forbids
applied to a different field. `change` is computed opportunistically
from app/stores/kpi_history.py's existing SD-22 store — this call
records today's reading there (append-only, same convention as every
other store in this repo) and diffs it against the immediately
preceding stored reading, so `change` already has real content on a
company's second and later calls, without this story needing to build
SD-23's own week-boundary logic.

SD-51 (As a founder, I want to choose five or six headline KPIs, so that
the scorecard shows what we track) is also built here now: `get_scorecard`
filters its already-computed six-KPI payload down to whichever five or
six keys this company has chosen via PUT /companies/{id}/headline-kpis
(app/routers/headline_kpi_selection.py, app/stores/headline_kpi_selection.py)
-- all six when no selection has ever been saved. This filter is applied
the same way, and for the same reason, as SD-21's `role` filter just
above: after `_build_scorecard` has fully computed the payload, as a
pure filter-by-key that drops KPIs without ever recomputing or mutating
one it keeps (app/metrics/role_views.py's own stated rule: "filtering a
list by a fixed key never mutates an element"). It runs before the
optional `role` filter, so a role view is always a further narrowing of
this company's own chosen set, never a way to see a KPI the company
deliberately dropped. Same as `role`, this selection filter is applied
only in `get_scorecard` and never inside `_build_scorecard` itself, so
SD-25's export endpoint below continues to always render the full
six-KPI scorecard regardless of any company's selection -- the same
"shared export always shows everything" behavior SD-21 already
established for role views, now extended to this filter too.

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

SD-25: As a user, I want to export the scorecard, so that I can share
it.

Endpoint: GET /companies/{id}/kpis/export?format=csv|pdf (AC: "A CSV
export and a PDF export download the current view with its labels.")

The export endpoint reuses `_build_scorecard` below — the exact same
KPI list `get_scorecard` returns — rather than recomputing anything
(DoD: "No AI arithmetic"; this story's only job is rendering numbers
SD-19 already produces). It passes `record_history=False`: recording a
new kpi_history reading is an SD-22 side effect of *viewing* the live
scorecard, and an export taken moments after a `GET /kpis` call must
not silently append a second same-day reading behind it — that would
corrupt SD-23's future week-over-week `change` math with a duplicate
"previous" reading. An export never writes to kpi_history; it only
reads the figures `get_scorecard` already computed (or would compute).

CSV formatting follows app/routers/reports.py's existing CSV convention
exactly: `csv.writer`, and the literal string "missing" wherever a
field couldn't be computed (code-quality.md: "a value that couldn't be
computed shows as missing — never silently as zero"), rather than
introducing a second formatting style in the same repo.

PDF formatting: "Code to reuse: None found for PDF" per the issue — this
is new. fpdf2 was picked as the PDF library: pure Python, no system
binary dependencies (unlike WeasyPrint, which needs Pango/Cairo
installed on the host), MIT-licensed, and the simplest API that still
lays out a basic label/value table, which is all this story's AC asks
for.
"""
import csv
import io
from datetime import date, datetime, timezone
from enum import Enum
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fpdf import FPDF
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.metrics.headline_kpis import HeadlineKpiValue, calculate_headline_kpis
from app.metrics.kpi_freshness import classify_freshness
from app.metrics.role_views import RoleView, get_metrics_by_category
from app.stores.companies import companies_store
from app.stores.crm_records import records_for_company
from app.stores.headline_kpi_selection import selected_kpis_for
from app.stores.kpi_history import record_reading, readings_for_kpi
from app.stores.kpis import goal_for
from app.stores.sync_runs import latest_run
from app.stores.weekly_report_imports import list_imports

router = APIRouter()


class ExportFormat(str, Enum):
    csv = "csv"
    pdf = "pdf"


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


def _diff_against_history(company_id: str, kpi: HeadlineKpiValue) -> float | None:
    """This KPI's change against the immediately preceding stored
    reading, without writing anything new — a read-only lookup over
    whatever `readings_for_kpi` already holds. A KPI with a missing
    value, or with no prior reading on record yet, has nothing to diff
    against — both return None, never a fabricated 0 change.
    """
    if kpi.value is None:
        return None
    existing = readings_for_kpi(company_id, kpi.kpi)
    if not existing:
        return None
    return round(kpi.value - existing[-1].value, 2)


def _record_and_diff(company_id: str, kpi: HeadlineKpiValue, as_of: date) -> float | None:
    """Diff today's value against the immediately preceding stored
    reading (read-only), then append today's reading to the SD-22
    history store (never overwrites a prior week — same append-only
    rule every store in this repo follows). A KPI with a missing value
    is never recorded (nothing real to append).
    """
    change = _diff_against_history(company_id, kpi)
    if kpi.value is not None:
        record_reading(company_id, kpi.kpi, as_of, kpi.value)
    return change


def _build_scorecard(company_id: str, *, record_history: bool) -> list[Kpi]:
    """The six headline KPIs for one company (AC: "a scorecard with six
    headline KPIs"), computed strictly from this company's own synced
    rows and own KPI history — never reachable through another
    company's id (row-level security).

    `record_history=True` (the live scorecard view, SD-19/SD-22) appends
    today's reading to kpi_history as a side effect of viewing it.
    `record_history=False` (SD-25's export) is a read-only rendering of
    the same figures and must never append a second same-day reading
    behind the live view's own (that would corrupt a later `change`
    diff with a duplicate "previous" reading).
    """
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
        if record_history:
            change = _record_and_diff(company_id, headline, today)
        else:
            change = _diff_against_history(company_id, headline)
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

    return kpis


@router.get("/companies/{company_id}/kpis", response_model=ScorecardResponse)
async def get_scorecard(
    company_id: str,
    role: Optional[RoleView] = Query(
        default=None,
        description=(
            "SD-21: filter the scorecard down to one role's view "
            "(executive, sales, marketing, implementation_and_cs). "
            "Omit for the full six-KPI scorecard. Filtering never "
            "changes any KPI's value -- only which KPIs are returned."
        ),
    ),
    user: dict = Depends(require_ainative_user),
) -> ScorecardResponse:
    """The six headline KPIs for one company (AC: "a scorecard with six
    headline KPIs"), filtered down to this company's chosen headline
    KPIs (SD-51 -- all six if no selection has ever been saved), then
    optionally filtered further to one role's view (SD-21). Scoped
    strictly by company_id — never reachable through another company's
    id (row-level security); both filters happen after `_build_scorecard`
    has fully computed this company-scoped payload, so neither can leak
    another company's data by construction, and neither alters a single
    KPI's value.
    """
    _require_company(company_id)
    kpis = _build_scorecard(company_id, record_history=True)

    chosen = set(selected_kpis_for(company_id))
    kpis = [kpi for kpi in kpis if kpi.kpi in chosen]

    if role is not None:
        filtered = get_metrics_by_category([kpi.model_dump() for kpi in kpis], role)
        kpis = [Kpi(**kpi) for kpi in filtered]

    return ScorecardResponse(kpis=kpis)


def _field_or_missing(value: float | str | None) -> str:
    """The literal string "missing" for a field that couldn't be
    computed, never a fabricated 0 or blank cell (code-quality.md: "a
    value that couldn't be computed shows as missing — never silently
    as zero") — same convention app/routers/reports.py's
    `_report_csv_bytes` already uses for this repo's other export.
    """
    return "missing" if value is None else str(value)


def _export_csv_bytes(kpis: list[Kpi]) -> bytes:
    """This company's current scorecard, rendered verbatim as CSV rows
    with its labels (AC: "download the current view with its labels")
    — same csv.writer / "missing"-literal convention as
    app/routers/reports.py's `_report_csv_bytes`, so every export in
    this repo reads the same way. No KPI value is recomputed here; each
    row renders exactly what `_build_scorecard` already produced (DoD:
    "No AI arithmetic").
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["label", "kpi", "value", "goal", "change", "status", "source"])
    for kpi in kpis:
        writer.writerow(
            [
                kpi.label,
                kpi.kpi,
                _field_or_missing(kpi.value),
                _field_or_missing(kpi.goal),
                _field_or_missing(kpi.change),
                kpi.status,
                kpi.source,
            ]
        )
    return buffer.getvalue().encode("utf-8")


def _export_pdf_bytes(company_name: str, kpis: list[Kpi]) -> bytes:
    """This company's current scorecard as a simple one-page PDF table
    (AC: "download the current view with its labels"). fpdf2 was picked
    as the PDF library for this story — see this module's docstring for
    why — and this function is the smallest table layout it offers: a
    header row of column labels, then one row per KPI, each cell
    rendered exactly as `_export_csv_bytes` renders the same field
    (same "missing" literal, no recomputation).
    """
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, f"{company_name} - KPI Scorecard", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(
        0, 8,
        f"Exported {datetime.now(timezone.utc).date().isoformat()}",
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.ln(4)

    columns = ["Label", "KPI", "Value", "Goal", "Change", "Status", "Source"]
    widths = [60, 35, 35, 30, 30, 30, 30]

    pdf.set_font("Helvetica", "B", 11)
    for header, width in zip(columns, widths):
        pdf.cell(width, 9, header, border=1)
    pdf.ln()

    pdf.set_font("Helvetica", "", 10)
    for kpi in kpis:
        row = [
            kpi.label,
            kpi.kpi,
            _field_or_missing(kpi.value),
            _field_or_missing(kpi.goal),
            _field_or_missing(kpi.change),
            kpi.status,
            kpi.source,
        ]
        for cell, width in zip(row, widths):
            pdf.cell(width, 9, cell, border=1)
        pdf.ln()

    return bytes(pdf.output())


@router.get("/companies/{company_id}/kpis/export", response_model=None)
async def export_scorecard(
    company_id: str,
    format: ExportFormat = ExportFormat.csv,
    user: dict = Depends(require_ainative_user),
) -> Response:
    """SD-25: download the current scorecard view with its labels, as
    either CSV or PDF (AC: "A CSV export and a PDF export download the
    current view with its labels.").

    404s when the company id doesn't exist — scoped strictly by
    company_id, same row-level isolation as `get_scorecard` above:
    `_build_scorecard` only ever reads this company's own synced rows
    and own KPI history, never another company's.
    """
    _require_company(company_id)
    company_name = companies_store[company_id].get("name", company_id)

    kpis = _build_scorecard(company_id, record_history=False)

    if format is ExportFormat.pdf:
        content = _export_pdf_bytes(company_name, kpis)
        return Response(
            content=content,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="kpis-{company_id}.pdf"'},
        )

    content = _export_csv_bytes(kpis)
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="kpis-{company_id}.csv"'},
    )
