"""SD-70: As a founder, I want cash and runway figures, so that the
report is complete.

Acceptance criteria:
- Cash, burn, runway and revenue growth come from the platform Ledger
  service.

Endpoint:
- POST /companies/{id}/kpis/ledger-sync

core's real Ledger KPI endpoints (GET /api/v1/ledger/kpis/summary,
confirmed live by reading core/src/backend/app/api/v1/ledger/kpis.py
directly) return cash_on_hand, burn_rate, runway_months and
total_revenue among other org-level metrics (kpis_service.py's
_HOME_CARD_ORDER). "Revenue growth" is not a separate metric name on
Ledger's side -- it is total_revenue's own period-over-period delta,
which Ledger already computes server-side and returns on every summary
row (`delta_percent`/`delta_absolute`) rather than something this
service recomputes (DoD: "No AI arithmetic" -- no arithmetic is done
here at all, Ledger's own numbers are forwarded verbatim).

This endpoint fetches that summary from app/connectors/ledger_kpis.py
and records each metric's value into this company's own
app/stores/kpi_history.py (SD-22's store) so the figure becomes
reachable everywhere that store already feeds: the existing
GET /companies/{id}/kpis/{kpi}/trend endpoint (SD-22) and SD-72's saved
reports (app/stores/reports.py's `_build_figure`) -- this is what makes
"the report complete" per the AC, without inventing a second,
parallel figure path next to the one SD-72 already built.

DoD:
- Starts with a failing test: tests/test_ledger_kpis_sync.py's red
  commit.
- Read-only connectors: the only Ledger call made is a GET against
  /api/v1/ledger/kpis/summary; nothing here writes back to Ledger.
- No AI arithmetic: every recorded value is Ledger's own verbatim
  metric_value; delta_percent/delta_absolute returned on this endpoint
  are Ledger's own precomputed numbers, never locally derived.
- Row-level security test passes: readings are recorded strictly under
  this company_id's own kpi_history_store bucket -- company A's sync
  can never write into or be read back through company B's id
  (tests/test_ledger_kpis_sync.py).
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.connectors.ledger_kpis import LedgerKpisError, get_kpi_summary
from app.stores.companies import companies_store
from app.stores.kpi_history import record_reading

router = APIRouter()


class LedgerKpiFigure(BaseModel):
    kpi: str
    value: Optional[float] = None
    unit: Optional[str] = None
    delta_percent: Optional[float] = None
    delta_absolute: Optional[float] = None


class LedgerKpiSyncResponse(BaseModel):
    company_id: str
    period_id: Optional[str] = None
    figures: list[LedgerKpiFigure]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.post(
    "/companies/{company_id}/kpis/ledger-sync",
    response_model=LedgerKpiSyncResponse,
)
async def sync_ledger_kpis(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> LedgerKpiSyncResponse:
    """Pull cash/burn/runway/revenue figures from the platform Ledger
    service and record each as a reading in this company's own KPI
    history, so they flow into the existing trend and report endpoints.

    A metric with no numeric value on Ledger's side (metric_value is
    null) is skipped rather than recorded as a fabricated 0 -- a figure
    that was never on Ledger's summary for this org simply stays absent
    from this company's history (code-quality.md: "a value that couldn't
    be computed shows as missing, never silently as zero").
    """
    _require_company(company_id)

    try:
        summary = await get_kpi_summary()
    except LedgerKpisError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Ledger data store unavailable",
        ) from exc

    today = date.today()
    figures: list[LedgerKpiFigure] = []
    for metric in summary.get("metrics", []):
        name = metric.get("metric_name")
        value = metric.get("metric_value")
        if not name or value is None:
            continue

        record_reading(company_id, name, today, float(value))
        figures.append(
            LedgerKpiFigure(
                kpi=name,
                value=float(value),
                unit=metric.get("metric_unit"),
                delta_percent=metric.get("delta_percent"),
                delta_absolute=metric.get("delta_absolute"),
            )
        )

    return LedgerKpiSyncResponse(
        company_id=company_id,
        period_id=summary.get("period_id"),
        figures=figures,
    )
