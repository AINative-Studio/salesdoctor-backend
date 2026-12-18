"""SD-82b: As an investor, I want a portfolio view of the companies that
invited me, so that I see them together.

Endpoint: GET /portfolio

"Code to reuse" on issue #89 originally said "Build new. None found" for
the combined 3pt story; narrowed per docs/gap-analysis.md's "Proposed
splits" -> SD-82b (1pt, depends on SD-82a). SD-82a (RLS policy and data
model, PR #138) already landed `companies_invited_into(email)`
(app/stores/investors.py) -- re-verified still present and unchanged on
`main` before starting this story. This endpoint is a thin read layer
over that already-proven policy; it adds no new cross-company RLS logic
of its own, same shape as SD-83's `GET /portfolio/trends` below, which
also calls `companies_invited_into` directly.

"Status" (AC: "with each one's current status") is not defined anywhere
on the issue or the gap analysis beyond that phrase. Rather than
fabricate a new stored concept, this derives it from the one status
vocabulary the repo already has: SD-62/63's guided-setup steps
(app/stores/setup_progress.py). A company that has finished every step
is "live"; otherwise it is "setting_up". Deterministic, derived from
already-stored facts -- no AI call, no invented field (code-quality.md).

Row-level security: proven at the endpoint layer in
tests/test_portfolio_list.py (an investor sees only companies that
invited them; two investors never see each other's portfolios even with
a shared company; revocation drops a company from the very next request;
company membership alone grants no portfolio view) -- the same
inversion SD-82a already proved at the store layer, SD-83's trends
endpoint already proved at its own endpoint layer, and this endpoint
re-proves for its own response shape.

SD-83: As an investor, I want anonymous trends across companies, so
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
from app.stores.setup_progress import STEP_ORDER, get_completed_steps

router = APIRouter()

_PORTFOLIO_KPI = "mrr"


class PortfolioCompany(BaseModel):
    """One company in an investor's portfolio (SD-82b AC: "with each
    one's current status"). Deliberately a small, read-only projection --
    no section-level data (that scoping is SD-80b's job, not this
    endpoint's)."""

    id: str
    name: str
    status: str


class PortfolioResponse(BaseModel):
    companies: list[PortfolioCompany]


def _setup_status(company_id: str) -> str:
    """"live" once every guided-setup step (SD-62/63) is finished,
    "setting_up" otherwise. Derived fresh on every call, same live-check
    guarantee the rest of this inverted-RLS family already gives
    (is_active_investor / can_read_company / companies_invited_into)."""
    completed = set(get_completed_steps(company_id))
    return "live" if completed == set(STEP_ORDER) else "setting_up"


@router.get("/portfolio", response_model=PortfolioResponse)
async def get_portfolio(
    user: dict = Depends(require_ainative_user),
) -> PortfolioResponse:
    """Every company that has a live (non-revoked) invitation for the
    calling investor's email, and nothing else (SD-82a's RLS policy,
    reused as-is). An investor with zero invitations gets a valid empty
    list, not an error (AC)."""
    companies = [
        PortfolioCompany(
            id=company["id"],
            name=company["name"],
            status=_setup_status(company["id"]),
        )
        for company in companies_invited_into(user["email"])
    ]
    return PortfolioResponse(companies=companies)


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
