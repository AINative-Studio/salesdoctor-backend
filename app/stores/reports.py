"""In-process monthly-report store, keyed by company_id.

SD-72 scope only: build a report from this company's own already-saved
KPI history (app/stores/kpi_history.py, SD-22), never from a fabricated
or AI-computed number — same deliberate in-memory scope as
app/stores/report_template.py (SD-71) and app/stores/companies.py
(SD-02), ahead of SD-04's real dedicated-Postgres RLS table. Swapping
this dict for the real table is SD-04's job, not SD-72's.

"Code to reuse" on the SD-72 issue names core's
src/backend/app/api/v1/ledger/reporting.py (`create_report`/`get_report`)
as "structurally close" — read directly before writing this module. Its
create/list/get shape (a Draft report row, created from request data,
looked up later by company + report id) is adapted below via
`create_report`/`list_reports`/`get_report`. Its own figure data comes
from a separate Ledger-side KPI service this repo doesn't have, so the
actual number-pulling logic here reads this repo's own
`kpi_history_store` instead — there is no shared figure-bundle model to
literally import across repos.

No "figure-bundle model" (the issue's phrase) existed anywhere in this
repo before this change (confirmed: no hits for that phrase, and
`kpi_history.py`'s `KpiReading` carries only `week_of`/`value`, no
source or pull-time) — `ReportFigure` below is the first thing in this
repo to carry source/pulled_at/label per number, extending the pattern
`KpiReading` started rather than replacing it.

Each number on a report is looked up by KPI name against this company's
`kpi_history_store` (SD-22) — the only real, already-synced/entered
multi-week number store this repo has today. There is no fixed
"headline KPI" registry anywhere in this codebase (confirmed: no
STANDARD_STAGES-style constant for KPI names — `kpi_history_store` is
keyed by whatever string name a caller already used), so the caller
names which KPIs belong on a report at creation time; this store never
invents a KPI list on its own.

A KPI with no stored reading yet produces a figure with `value=None`,
`source=None`, and `pulled_at=None` — AC: "A missing source shows as
missing" (and code-quality.md: "a value that couldn't be computed shows
as missing, never silently as zero"). This read path never calls an AI
model (DoD: "No AI arithmetic") — the only KPI math involved
(`readings_for_kpi`'s sort) is unchanged plain Python from SD-22.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.stores.kpi_history import readings_for_kpi


class ReportFigure(BaseModel):
    """One number on a report, always carrying where it came from.

    AC: "Every number shows source, pull time and label." A figure for a
    KPI with no saved reading yet has `value`/`source`/`pulled_at` all
    `None` rather than a fabricated 0 — the missing-source case the AC
    calls out by name.
    """

    label: str
    kpi: str
    value: Optional[float] = None
    source: Optional[str] = None
    pulled_at: Optional[datetime] = None


class ReportApproval(BaseModel):
    """SD-75: the recorded approval of one report version.

    Recorded with core's platform e-signature service (per the AC:
    "Approval is recorded with the platform e-signature service, naming
    the version and time.") -- ``signing_reference`` and ``signed_at``
    come straight from that service's own signed record, never computed
    locally, so this is the real audit trail, not a local stand-in.
    """

    signing_reference: str
    report_id: str = Field(description="The exact report version this approval names.")
    approved_by_email: str
    signed_at: str


class Report(BaseModel):
    id: str
    company_id: str
    period: str
    created_at: datetime
    figures: List[ReportFigure] = Field(default_factory=list)
    approval: Optional[ReportApproval] = None


#: Keyed by company_id, each entry append-only (never overwritten by a
#: later report for the same period) — same rule as kpi_history_store
#: and sync_runs_store: a new report must never erase an earlier one.
reports_store: Dict[str, List[Report]] = {}


def _build_figure(company_id: str, kpi: str, label: str) -> ReportFigure:
    """Latest saved reading for one KPI, or a missing figure.

    Reads the *latest* stored reading (readings_for_kpi returns them
    oldest-to-newest) — the most recent number this company has actually
    saved for that KPI, never an average or an invented interpolation.
    """
    readings = readings_for_kpi(company_id, kpi)
    if not readings:
        return ReportFigure(label=label, kpi=kpi, value=None, source=None, pulled_at=None)

    latest = readings[-1]
    return ReportFigure(
        label=label,
        kpi=kpi,
        value=latest.value,
        source="kpi_history",
        pulled_at=datetime.now(timezone.utc),
    )


def create_report(company_id: str, period: str, kpis: Dict[str, str]) -> Report:
    """Build and save a new report from this company's own saved numbers.

    `kpis` maps each KPI name to the label it should show on the report
    (e.g. {"mrr": "Monthly Recurring Revenue"}) — the caller names which
    numbers belong on this report; this store never guesses a KPI list.
    Scoped strictly by company_id: the figures it builds only ever read
    *this* company's kpi_history_store entries.
    """
    figures = [_build_figure(company_id, kpi, label) for kpi, label in kpis.items()]
    report = Report(
        id=str(uuid.uuid4()),
        company_id=company_id,
        period=period,
        created_at=datetime.now(timezone.utc),
        figures=figures,
    )
    reports_store.setdefault(company_id, []).append(report)
    return report


def list_reports(company_id: str) -> List[Report]:
    """Every saved report for this company, oldest first. Scoped strictly
    by company_id — never reachable via another company's id."""
    return list(reports_store.get(company_id, []))


def get_report(company_id: str, report_id: str) -> Optional[Report]:
    """One saved report, or None if it doesn't exist *for this company*.

    Looked up only within this company's own bucket of reports—a report
    id that belongs to a different company is indistinguishable from an
    unknown id (row-level isolation, same pattern as
    app/stores/report_template.py).
    """
    for report in reports_store.get(company_id, []):
        if report.id == report_id:
            return report
    return None


class ReportAlreadyApprovedError(Exception):
    """Raised when a report version that already carries a signed
    approval is approved again.

    A report is append-only once created (this module's own docstring);
    its approval is the same -- a signed e-signature record is evidence
    and must never be silently replaced by a second one for the same
    version (same immutability rule core's own document-signatures
    service enforces with its 409 on an already-signed record).
    """


async def approve_report(
    company_id: str,
    report_id: str,
    *,
    approver_name: str,
    approver_email: str,
) -> Report:
    """SD-75: approve one report version via core's platform e-signature
    service (document e-signature API, Issue #11740 -- see
    app/connectors/document_signatures.py's module docstring for why
    this API, not the ledger review/sign flow the issue names, is the
    one actually reachable over HTTP today).

    AC: "Approval is recorded with the platform e-signature service,
    naming the version and time." Each saved `Report.id` is already
    "one version" (this module's own docstring: append-only, immutable
    once created) — `document_id` is this company's stable report
    identity, and `document_version` is the exact `report.id` approved,
    so the signed record names exactly which version was approved. The
    `signed_at` timestamp on the returned record (core's own server
    time, not computed locally) is what gets stored as the approval
    time.

    Scoped strictly by company_id — only ever looks up and mutates a
    report already reachable through *this* company's own bucket
    (`get_report`), so an id that belongs to a different company can
    never be approved through this call.

    Raises ReportAlreadyApprovedError if this report version already
    carries a signed approval — a second approval is never recorded
    over an existing one.
    """
    # Imported lazily to avoid a module-level import cycle between the
    # store and the connector; also makes monkeypatching the connector's
    # functions in tests reach this call (the module, not a rebound
    # local name, is what's patched).
    from app.connectors import document_signatures as document_signatures_client

    report = get_report(company_id, report_id)
    if report is None:
        return None  # type: ignore[return-value]  # caller 404s on None

    if report.approval is not None:
        raise ReportAlreadyApprovedError(
            f"Report {report_id} is already approved"
        )

    created = await document_signatures_client.create_signature_request(
        document_id=f"salesdoctor-report-{company_id}",
        document_version=report.id,
        signer_name=approver_name,
        signer_email=approver_email,
    )
    signed = await document_signatures_client.sign_request(
        signing_reference=created["signing_reference"],
        typed_full_name=approver_name,
    )

    report.approval = ReportApproval(
        signing_reference=signed["signing_reference"],
        report_id=report_id,
        approved_by_email=approver_email,
        signed_at=signed["signed_at"],
    )
    return report
