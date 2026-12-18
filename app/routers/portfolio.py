"""SD-83: As an investor, I want anonymous trends across companies, so
that I see patterns without names.

Endpoint: GET /portfolio/trends

"Code to reuse" verification (issue #90 names `core`'s
`app/zerodb/lakehouse/` — `query_engine.py`, `analytics.py`,
`scoped_query.py`). Read directly before writing any code here:
`scoped_query.py` is a real, substantial DuckDB engine, but it is scoped
the opposite way this story needs — it confines one caller to exactly
one project's own Parquet partition (`tenant={project_id}/...`) over raw
IoT sensor tables (ais/radar/sonar/weather/...), specifically so a
caller can never read another tenant's data. This story's job is the
inverse: deliberately aggregate **across** every company that invited
this investor, with identity stripped. There is no cross-tenant
aggregation pattern in `core`'s lakehouse to adapt, and the domain
(sensor telemetry vs. company KPI history) doesn't match either — so
this builds on this service's own `kpi_history_store` (SD-22/81's
per-company numbers store) instead of the lakehouse engine. See this
story's PR description for the full reuse note.

Row-level security (the deliverable, not an afterthought — code-
quality.md): a company's trend only ever appears in an investor's
portfolio while that company has a live (non-revoked) invitation for
that investor's email — `investors_store.companies_invited_into`
(SD-82a's cross-company RLS policy, landed separately per the gap
analysis's split precedent), the same live-checked-every-call guarantee
`is_active_investor`/`can_read_company` already give SD-80a/SD-81. See
tests/test_portfolio_trends.py, written first:
- an uninvited company never appears, even alongside invited ones
- revoking access drops that company from the very next request
- two investors see disjoint portfolios (cross-investor isolation, not
  just cross-company)
- no response field carries a real company name or company id in any
  form — AC: "Trends show no company names"

Anonymization: each company is given an opaque `company_ref` that is
stable within one response (so a client can tell two readings apart as
belonging to the same company) but is never the real company id or name,
and is derived per-request (not persisted) so it carries no information
about ordering across calls either.
"""
import hashlib

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.investors import companies_invited_into
from app.stores.kpi_history import KpiReading, readings_for_kpi

router = APIRouter()

_PORTFOLIO_KPI = "mrr"


class Comparison(BaseModel):
    """Same shape/guarantee as kpi_trend.py's Comparison: percent is None,
    never a divide-by-zero or a fabricated 0, when there is nothing to
    compare against."""

    current_value: float
    previous_value: float
    absolute_delta: float
    percent_delta: float | None


class CompanyTrend(BaseModel):
    """Deliberately has no `company_id`/`company_name`/`name` field —
    only an opaque `company_ref` (AC: 'Trends show no company names')."""

    company_ref: str
    kpi: str
    readings: list[KpiReading]
    comparison: Comparison | None


class PortfolioTrendsResponse(BaseModel):
    trends: list[CompanyTrend]


def _calculate_delta(current: float, previous: float) -> Comparison:
    """Same port of smb-dash's calculateDelta used by kpi_trend.py."""
    absolute = current - previous
    percent = ((current - previous) / abs(previous)) * 100 if previous != 0 else None
    return Comparison(
        current_value=current,
        previous_value=previous,
        absolute_delta=absolute,
        percent_delta=percent,
    )


def _anonymize(company_id: str, viewer_email: str) -> str:
    """A one-way, per-viewer opaque reference. Salting with the viewer's
    own email means two different investors who happen to share a
    company would still each see an unguessable-to-them ref, and neither
    ref leaks the real company_id (the hash is of email+id, truncated,
    one-way)."""
    digest = hashlib.sha256(f"{viewer_email}:{company_id}".encode()).hexdigest()
    return f"company-{digest[:12]}"


@router.get("/portfolio/trends", response_model=PortfolioTrendsResponse)
async def get_portfolio_trends(
    user: dict = Depends(require_ainative_user),
) -> PortfolioTrendsResponse:
    """Anonymous MRR trend for every company that has actively invited
    this investor. A user who is not an actively-invited investor
    anywhere gets a valid empty portfolio, not an error — absence of
    access is a valid empty state (code-quality.md: never fabricate, but
    also never treat a legitimate empty result as a failure)."""
    trends: list[CompanyTrend] = []
    for company in companies_invited_into(user["email"]):
        company_id = company["id"]
        readings = readings_for_kpi(company_id, _PORTFOLIO_KPI)
        if not readings:
            continue
        comparison = None
        if len(readings) >= 2:
            comparison = _calculate_delta(readings[-1].value, readings[-2].value)
        trends.append(
            CompanyTrend(
                company_ref=_anonymize(company_id, user["email"]),
                kpi=_PORTFOLIO_KPI,
                readings=readings,
                comparison=comparison,
            )
        )
    return PortfolioTrendsResponse(trends=trends)
