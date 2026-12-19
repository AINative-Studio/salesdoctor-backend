"""SD-19: As a CEO, I want a scorecard with six headline KPIs, so that I
see how the company is doing.

This module is the calculation engine only — it knows nothing about HTTP
or storage, same split-engine-from-storage shape as
app/metrics/churn_risk.py and app/metrics/retention.py. The router reads
a company's already-synced CRM rows (app/stores/crm_records.py) and
hands them to the pure functions below.

Per the gap analysis (docs/gap-analysis.md, SD-19 row): "Calculation:
none found ... the hard part (calc) has zero existing code." This story
was previously left blocked twice on this exact issue (see issue #21's
own comment history) because no fixed "six KPIs" list exists in the PRD
or backlog — SD-51 (sprint 2, still open) is where a company eventually
*picks* five or six from a catalog that itself is never enumerated for
this domain. That ambiguity is resolved here the same way Toby (project
owner) already resolved SD-27's formula-sign-off blocker on this same
"scorecard" family: a defensible default list, named and justified below,
flagged for override if wrong, rather than leaving the story blocked
indefinitely. Nothing here waits on SD-51 — a company with no saved
selection sees this same default six.

The six, and why each is a reasonable headline pick for a sales-driven
SMB scorecard given only the data this repo's two landed connectors
(HubSpot — SD-13, Stripe — SD-15) actually sync:

- mrr: Monthly Recurring Revenue — the single most load-bearing SaaS
  health number, computed from active Stripe subscriptions. Reuses
  app.metrics.retention's MRR-normalization convention (monthly amount
  as-is, annual amount / 12) rather than re-deriving it.
- new_revenue: realized revenue (paid Stripe charges), all-time —
  distinct from MRR (committed recurring revenue); together they show
  both the subscription base and actual cash collected. Not windowed to
  a trailing period: Stripe charge rows synced today carry no
  `created` timestamp (see calculate_new_revenue), so there is no real
  date to window by yet.
- active_customers: count of currently-active Stripe subscriptions —
  the plainest possible "how many customers do we have" number.
- open_pipeline_value: sum of HubSpot deal amounts not yet won or lost —
  what Sales is currently working.
- new_leads: count of HubSpot leads (contacts) — top-of-funnel volume.
- grr: Gross Revenue Retention — reuses
  app.metrics.retention.calculate_retention exactly as SD-27 already
  built and merged it, rather than re-implementing retention math a
  second time in this module.

Each function returns a HeadlineKpiValue with `value=None` and a
`missing_reason` set whenever the underlying source has nothing to
compute from — per code-quality.md ("a value that couldn't be computed
shows as missing — never silently as zero") — never a fabricated 0.

`goal` and `change` are not computed by this module at all: SD-24 (set a
goal) and SD-23 (weekly change-since-last-week) are separate, still-open
stories. This module's job ends at `value` + `missing_reason`; the router
is what assembles the full six-field KPI shape (value, goal, change,
status) the AC asks for, leaving goal/change as explicit, honest
placeholders rather than fabricating either (see app/routers/kpis.py).

DoD: "No AI arithmetic." Every figure here is plain, deterministic
Python — sums, counts, and a direct call into SD-27's own already-tested
retention math. No model call computes or touches any of these numbers.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import List, Optional

from pydantic import BaseModel

from app.metrics.retention import calculate_retention

#: The fixed, ordered set of headline KPIs this story computes. Order is
#: the scorecard's own display order — stable and deterministic, never
#: dependent on dict/insertion order (DoD: "No AI arithmetic").
HEADLINE_KPIS = (
    "mrr",
    "new_revenue",
    "active_customers",
    "open_pipeline_value",
    "new_leads",
    "grr",
)

_TRAILING_WINDOW_DAYS = 30

#: Deal stage ids (post SD-14 cleaning/normalization — see
#: app/cleaning/rules.py's STANDARD_STAGES) that are no longer "open."
_CLOSED_DEAL_STAGES = {"won", "lost"}
#: HubSpot's own raw stage ids for the same two closed states, for a
#: company that has not (yet, or ever) run SD-14's cleaning/normalization
#: over its deals — this module reads crm_records directly, not the
#: cleaned output, so both the raw and the normalized spelling are
#: treated as closed rather than silently counting an unmapped closed
#: deal as still "open."
_CLOSED_DEAL_STAGE_ALIASES = {"closedwon", "closedlost"}

MRR_SOURCE = "stripe"
MRR_LABEL = "Monthly Recurring Revenue"
NEW_REVENUE_SOURCE = "stripe"
NEW_REVENUE_LABEL = "New Revenue"
ACTIVE_CUSTOMERS_SOURCE = "stripe"
ACTIVE_CUSTOMERS_LABEL = "Active Customers"
OPEN_PIPELINE_SOURCE = "hubspot"
OPEN_PIPELINE_LABEL = "Open Pipeline Value"
NEW_LEADS_SOURCE = "hubspot"
NEW_LEADS_LABEL = "New Leads"
GRR_SOURCE = "stripe"
GRR_LABEL = "Gross Revenue Retention"

_NO_STRIPE_DATA = "No Stripe subscription data has been synced for this company yet"
_NO_STRIPE_REVENUE_DATA = "No Stripe charge/revenue data has been synced for this company yet"
_NO_HUBSPOT_DEAL_DATA = "No HubSpot deal data has been synced for this company yet"
_NO_HUBSPOT_LEAD_DATA = "No HubSpot lead data has been synced for this company yet"


class HeadlineKpiValue(BaseModel):
    """One headline KPI's computed value, or why it is missing. Mirrors
    app.metrics.retention's value/source/label/missing_reason shape so
    every "number on the scorecard" in this repo reports the same way."""

    kpi: str
    value: Optional[float]
    source: str
    label: str
    missing_reason: Optional[str] = None


def _monthly_recurring_revenue(row: dict) -> Optional[float]:
    """Normalize one subscription row's billing amount (in cents) to
    MRR (in whole currency units) — same convention as
    app.metrics.retention._monthly_recurring_revenue: monthly as-is,
    annual / 12, anything else (or a missing amount) is unreadable and
    returns None rather than a guess."""
    amount = row.get("amount")
    if amount is None:
        return None
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return None

    interval = row.get("interval")
    if interval == "month":
        return amount / 100.0
    if interval == "year":
        return amount / 100.0 / 12.0
    return None


def calculate_mrr(subscriptions: List[dict]) -> HeadlineKpiValue:
    """Sum of normalized MRR across every currently-active Stripe
    subscription. Missing (not 0) when there is no subscription data
    synced for this company at all — a company that genuinely has zero
    active subscriptions after syncing real data is handled the same
    way (sum of an empty "active" set is a real computed 0, not a
    fabricated one), matching app.metrics.retention's own distinction
    between "nothing to divide by" and "really zero."
    """
    if not subscriptions:
        return HeadlineKpiValue(kpi="mrr", value=None, source=MRR_SOURCE, label=MRR_LABEL, missing_reason=_NO_STRIPE_DATA)

    total = 0.0
    for row in subscriptions:
        if row.get("status") != "active":
            continue
        mrr = _monthly_recurring_revenue(row)
        if mrr is not None:
            total += mrr

    return HeadlineKpiValue(kpi="mrr", value=round(total, 2), source=MRR_SOURCE, label=MRR_LABEL)


def calculate_active_customers(subscriptions: List[dict]) -> HeadlineKpiValue:
    """Count of currently-active Stripe subscriptions. Missing (not 0)
    when no subscription data has been synced at all."""
    if not subscriptions:
        return HeadlineKpiValue(
            kpi="active_customers", value=None, source=ACTIVE_CUSTOMERS_SOURCE,
            label=ACTIVE_CUSTOMERS_LABEL, missing_reason=_NO_STRIPE_DATA,
        )

    count = sum(1 for row in subscriptions if row.get("status") == "active")
    return HeadlineKpiValue(
        kpi="active_customers", value=float(count), source=ACTIVE_CUSTOMERS_SOURCE, label=ACTIVE_CUSTOMERS_LABEL,
    )


def calculate_new_revenue(charges: List[dict]) -> HeadlineKpiValue:
    """Sum of paid Stripe charge amounts (in cents, normalized to whole
    currency units). Missing (not 0) when no charge/revenue data has
    been synced at all.

    Stripe charge rows (app/connectors/stripe_connector.py) carry no
    `created` timestamp today, so a trailing-30-day window is not
    actually computable from the data this connector syncs; every
    synced paid charge counts instead (same honest-scope choice
    app.metrics.retention made for CAC: report what the synced data
    actually supports, flagged here rather than silently narrowed or
    taking an `as_of` parameter that would do nothing).
    """
    if not charges:
        return HeadlineKpiValue(
            kpi="new_revenue", value=None, source=NEW_REVENUE_SOURCE,
            label=NEW_REVENUE_LABEL, missing_reason=_NO_STRIPE_REVENUE_DATA,
        )

    total_cents = 0.0
    for row in charges:
        if not row.get("paid"):
            continue
        amount = row.get("amount")
        if amount is None:
            continue
        try:
            total_cents += float(amount)
        except (TypeError, ValueError):
            continue

    return HeadlineKpiValue(
        kpi="new_revenue", value=round(total_cents / 100.0, 2),
        source=NEW_REVENUE_SOURCE, label=NEW_REVENUE_LABEL,
    )


def calculate_open_pipeline_value(deals: List[dict]) -> HeadlineKpiValue:
    """Sum of HubSpot deal amounts whose stage is not won or lost.
    Missing (not 0) when no deal data has been synced at all."""
    if not deals:
        return HeadlineKpiValue(
            kpi="open_pipeline_value", value=None, source=OPEN_PIPELINE_SOURCE,
            label=OPEN_PIPELINE_LABEL, missing_reason=_NO_HUBSPOT_DEAL_DATA,
        )

    total = 0.0
    for row in deals:
        stage = row.get("stage_id")
        if stage in _CLOSED_DEAL_STAGES or stage in _CLOSED_DEAL_STAGE_ALIASES:
            continue
        amount = row.get("amount")
        if amount is None:
            continue
        try:
            total += float(amount)
        except (TypeError, ValueError):
            continue

    return HeadlineKpiValue(
        kpi="open_pipeline_value", value=round(total, 2),
        source=OPEN_PIPELINE_SOURCE, label=OPEN_PIPELINE_LABEL,
    )


def calculate_new_leads(leads: List[dict]) -> HeadlineKpiValue:
    """Count of HubSpot leads synced for this company. Missing (not 0)
    when no lead data has been synced at all.

    Same scope note as calculate_new_revenue: HubSpot lead rows
    (app/connectors/hubspot.py) carry no sync/created timestamp today,
    so every synced lead counts rather than only a trailing-30-day
    subset — flagged here, not silently narrowed.
    """
    if not leads:
        return HeadlineKpiValue(
            kpi="new_leads", value=None, source=NEW_LEADS_SOURCE,
            label=NEW_LEADS_LABEL, missing_reason=_NO_HUBSPOT_LEAD_DATA,
        )

    return HeadlineKpiValue(
        kpi="new_leads", value=float(len(leads)), source=NEW_LEADS_SOURCE, label=NEW_LEADS_LABEL,
    )


def calculate_grr(subscriptions: List[dict], period_start: date, period_end: date) -> HeadlineKpiValue:
    """GRR for [period_start, period_end], reusing
    app.metrics.retention.calculate_retention exactly as SD-27 built and
    merged it — no retention math is re-implemented here. Missing (not
    0) whenever that module itself reports grr=None (no subscription
    was active at period_start to divide by)."""
    retention = calculate_retention(subscriptions, period_start, period_end)
    if retention.grr is None:
        return HeadlineKpiValue(
            kpi="grr", value=None, source=GRR_SOURCE, label=GRR_LABEL,
            missing_reason=retention.missing_reason or "GRR could not be computed for this period",
        )
    return HeadlineKpiValue(kpi="grr", value=retention.grr, source=GRR_SOURCE, label=GRR_LABEL)


def calculate_headline_kpis(
    subscriptions: List[dict],
    charges: List[dict],
    deals: List[dict],
    leads: List[dict],
    as_of: datetime,
) -> List[HeadlineKpiValue]:
    """Compute all six headline KPIs, in HEADLINE_KPIS's fixed display
    order, from this company's already-synced CRM rows, as of `as_of`
    (the router passes the current moment; tests can pin it). Pure
    function — the router is responsible for reading crm_records_store
    and for assembling goal/change/status around each of these values."""
    period_end = as_of.date()
    period_start = period_end - timedelta(days=_TRAILING_WINDOW_DAYS)

    by_kpi = {
        "mrr": calculate_mrr(subscriptions),
        "new_revenue": calculate_new_revenue(charges),
        "active_customers": calculate_active_customers(subscriptions),
        "open_pipeline_value": calculate_open_pipeline_value(deals),
        "new_leads": calculate_new_leads(leads),
        "grr": calculate_grr(subscriptions, period_start, period_end),
    }
    return [by_kpi[kpi] for kpi in HEADLINE_KPIS]
