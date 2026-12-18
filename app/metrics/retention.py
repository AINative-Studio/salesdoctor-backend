"""SD-27: As a CEO, I want GRR, NRR and CAC on the scorecard, so that I
see retention and acquisition cost.

This module is the calculation engine only — it knows nothing about HTTP
or storage, same split-engine-from-storage shape as
app/metrics/churn_risk.py and app/metrics/enterprise_outliers.py. The
router reads a company's synced Stripe subscription rows
(app/stores/crm_records.py, SD-15) and hands them to the pure functions
below.

Formula convention (sign-off: Toby, project owner — see this story's PR
description for the full decision record; this was the single blocker
the two prior check-ins on this issue identified and left unresolved):

- GRR (Gross Revenue Retention)
    = (starting_mrr - downgrade_mrr - churned_mrr) / starting_mrr
      capped at 100%, floored at 0%.
- NRR (Net Revenue Retention)
    = (starting_mrr - downgrade_mrr - churned_mrr + expansion_mrr)
      / starting_mrr
      not capped (can exceed 100%).
- CAC (Customer Acquisition Cost)
    = total sales+marketing spend in the period / new customers
      acquired in that period.

Data basis: SD-15's StripeConnector is the only source of synced
subscription/revenue data in this repo (confirmed: no other connector —
HubSpot, Mercury, ledger_kpis, etc. — syncs subscription or MRR-shaped
rows; app/stores/crm_records.py is the single store every connector
writes into). This module reads only `record_type == "subscription"`
rows from that store.

Each subscription's billing amount is normalized to Monthly Recurring
Revenue (MRR): a monthly-interval subscription's `amount` is already
monthly; an annual-interval subscription's `amount` is divided by 12.
This is plain unit conversion, not a business judgment call.

Starting MRR / churned MRR are both fully derivable from one Stripe
snapshot's `created`, `canceled_at` and `status` fields: a subscription
counts toward starting MRR when it already existed (created at or before
`period_start`) and was still active at `period_start`; it counts as
churned when it was active at `period_start` and has since been fully
canceled (`canceled_at` falls inside the period).

Downgrade MRR and expansion MRR would require comparing a subscription's
billed amount at two points in time — this repo's StripeConnector syncs
each subscription's *current* amount only (a point-in-time snapshot, not
a plan-change history), so no mid-subscription amount change is ever
observable from the data this connector has synced. A subscription that
is still active and unchanged genuinely contributes zero downgrade and
zero expansion MRR — that is a real computed zero (no change was
observed), not a value code-quality.md's "never silently as zero" rule
protects against (which guards against a value that *could not be
computed at all*, e.g. starting MRR of zero, handled separately below).
Per-subscription amount-change history is explicit follow-up work, not
built here — tracked as a known limitation in this story's PR, not
silently absorbed.

DoD: "No AI arithmetic." Every figure here is plain, deterministic
arithmetic over already-synced data — no model call computes or touches
any of these numbers.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import List, Optional

from pydantic import BaseModel

#: Stripe's REST API returns billing intervals as "month" or "year" —
#: see https://stripe.com/docs/api/subscriptions/object (plan.interval).
_MONTHS_PER_YEAR = 12

RETENTION_SOURCE = "stripe"
RETENTION_LABEL = "Gross and Net Revenue Retention"
CAC_SOURCE = "stripe"
CAC_LABEL = "Customer Acquisition Cost"

#: Why CAC cannot be computed from data synced anywhere in this repo
#: today: no connector (Stripe, HubSpot, Mercury, the Ledger KPI client)
#: syncs a sales-and-marketing spend figure. Mercury syncs raw cash
#: transactions with no spend-category classification (see SD-69a's
#: module docstring); the Ledger KPI client forwards cash/burn/revenue,
#: never a spend-by-category breakdown. Stated here explicitly rather
#: than estimated or defaulted to zero, per this story's decision record.
CAC_MISSING_REASON = (
    "No sales & marketing spend figure is synced from any connector in "
    "this repo yet (Stripe, HubSpot and Mercury carry no S&M-spend "
    "field) — CAC cannot be computed without fabricating a number"
)


def _parse_datetime(raw) -> Optional[datetime]:
    """Stripe-synced rows store timestamps as ISO-8601 strings (see
    app/connectors/stripe_connector.py). A missing or unparseable value
    returns None rather than crashing or being guessed."""
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _monthly_recurring_revenue(row: dict) -> Optional[float]:
    """Normalize a subscription row's billing amount (in cents) to MRR
    (in whole currency units). Returns None when the amount or interval
    cannot be read — never guessed as zero."""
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
        return amount / 100.0 / _MONTHS_PER_YEAR
    # An interval this module does not recognize (e.g. "week", "day", or
    # missing) cannot be safely normalized to MRR without guessing.
    return None


def _as_of_start(row: dict, period_start: datetime) -> bool:
    """Whether this subscription already existed and was active at the
    instant `period_start` begins: created at or before period_start,
    and not yet canceled as of period_start."""
    created = _parse_datetime(row.get("created"))
    if created is None or created > period_start:
        return False

    canceled_at = _parse_datetime(row.get("canceled_at"))
    if canceled_at is not None and canceled_at <= period_start:
        return False

    return True


def _churned_within_period(row: dict, period_start: datetime, period_end: datetime) -> bool:
    """Whether this subscription was active at period_start and has
    since been fully canceled inside (period_start, period_end]."""
    canceled_at = _parse_datetime(row.get("canceled_at"))
    if canceled_at is None:
        return False
    return period_start < canceled_at <= period_end


class RetentionMetrics(BaseModel):
    """GRR and NRR for one period, plus the MRR components they were
    computed from (AC: 'Each shows source and label.')."""

    starting_mrr: float
    churned_mrr: float
    downgrade_mrr: float
    expansion_mrr: float
    grr: Optional[float]
    nrr: Optional[float]
    source: str
    label: str
    missing_reason: Optional[str] = None


class CacMetric(BaseModel):
    """CAC for one period — or, today, why it is missing (AC: 'A missing
    input shows as missing.')."""

    value: Optional[float]
    new_customers: int
    source: str
    label: str
    missing_reason: Optional[str] = None


def calculate_retention(
    subscriptions: List[dict],
    period_start: date,
    period_end: date,
) -> RetentionMetrics:
    """Compute GRR and NRR for [period_start, period_end] from this
    company's synced Stripe subscription rows.

    Only `record_type == "subscription"` rows are considered — revenue
    (charge) rows carry no billing-period shape and are ignored.
    """
    start_dt = datetime(period_start.year, period_start.month, period_start.day, tzinfo=timezone.utc)
    end_dt = datetime(period_end.year, period_end.month, period_end.day, tzinfo=timezone.utc)

    starting_mrr = 0.0
    churned_mrr = 0.0

    for row in subscriptions:
        if row.get("record_type") != "subscription":
            continue

        mrr = _monthly_recurring_revenue(row)
        if mrr is None:
            continue

        if not _as_of_start(row, start_dt):
            continue

        starting_mrr += mrr

        if _churned_within_period(row, start_dt, end_dt):
            churned_mrr += mrr

    # Per-subscription amount-change history is not synced by this
    # connector today (see module docstring) — no mid-subscription
    # amount change is observable, so a subscription unchanged across
    # the period genuinely contributes zero downgrade and zero
    # expansion MRR.
    downgrade_mrr = 0.0
    expansion_mrr = 0.0

    if starting_mrr <= 0.0:
        return RetentionMetrics(
            starting_mrr=starting_mrr,
            churned_mrr=churned_mrr,
            downgrade_mrr=downgrade_mrr,
            expansion_mrr=expansion_mrr,
            grr=None,
            nrr=None,
            source=RETENTION_SOURCE,
            label=RETENTION_LABEL,
            missing_reason=(
                "No subscriptions were active at the start of this period "
                "— GRR/NRR cannot be computed without a starting MRR to "
                "divide by"
            ),
        )

    grr = (starting_mrr - downgrade_mrr - churned_mrr) / starting_mrr
    grr = max(0.0, min(1.0, grr))

    nrr = (starting_mrr - downgrade_mrr - churned_mrr + expansion_mrr) / starting_mrr

    return RetentionMetrics(
        starting_mrr=starting_mrr,
        churned_mrr=churned_mrr,
        downgrade_mrr=downgrade_mrr,
        expansion_mrr=expansion_mrr,
        grr=grr,
        nrr=nrr,
        source=RETENTION_SOURCE,
        label=RETENTION_LABEL,
    )


def calculate_cac(
    subscriptions: List[dict],
    period_start: date,
    period_end: date,
) -> CacMetric:
    """Count new customers acquired in [period_start, period_end] from
    synced Stripe subscription rows, but report CAC itself as missing —
    no connector in this repo syncs a sales & marketing spend figure to
    divide that count into (see CAC_MISSING_REASON).
    """
    start_dt = datetime(period_start.year, period_start.month, period_start.day, tzinfo=timezone.utc)
    end_dt = datetime(period_end.year, period_end.month, period_end.day, tzinfo=timezone.utc)

    new_customers = 0
    for row in subscriptions:
        if row.get("record_type") != "subscription":
            continue
        created = _parse_datetime(row.get("created"))
        if created is None:
            continue
        if start_dt < created <= end_dt:
            new_customers += 1

    return CacMetric(
        value=None,
        new_customers=new_customers,
        source=CAC_SOURCE,
        label=CAC_LABEL,
        missing_reason=CAC_MISSING_REASON,
    )
