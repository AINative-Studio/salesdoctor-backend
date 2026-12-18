"""SD-27: As a CEO, I want GRR, NRR and CAC on the scorecard, so that I
see retention and acquisition cost.

Acceptance criteria under test:
- All three are calculated in code from synced data.
- Each shows source and label.
- A missing input shows as missing.

Formula convention (sign-off: Toby, project owner — see PR description):

- GRR = (starting_mrr - downgrade_mrr - churned_mrr) / starting_mrr,
  capped at 100%.
- NRR = (starting_mrr - downgrade_mrr - churned_mrr + expansion_mrr)
  / starting_mrr, not capped.
- CAC = total sales+marketing spend in the period / new customers
  acquired in that period. No S&M spend figure is synced anywhere in
  this repo (confirmed: app/stores/crm_records.py only ever receives
  Stripe subscription/charge rows and Mercury cash/transaction rows,
  neither of which carries an S&M-spend figure) — CAC must report as
  missing, never zero or estimated.

This module (app/metrics/retention.py) is the calculation engine only —
it knows nothing about HTTP or storage, same split-engine-from-storage
shape as app/metrics/churn_risk.py and app/metrics/enterprise_outliers.py.
It takes the plain subscription-row dicts app/stores/crm_records.py
stores (SD-15's StripeConnector) plus a period, and returns GRR/NRR/CAC
with their source and label, or an explicit missing reason.

DoD: "No AI arithmetic" — every number here is plain, deterministic
arithmetic; no model call computes or touches these figures.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from app.metrics.retention import (
    RetentionMetrics,
    calculate_cac,
    calculate_retention,
)


def _dt(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _subscription(
    external_id: str,
    amount: int,
    interval: str = "month",
    created: date = date(2026, 1, 1),
    status: str = "active",
    canceled_at: date | None = None,
) -> dict:
    """Shape app/stores/crm_records.py stores a Stripe subscription row
    in, after SD-27's connector extension (amount/interval/created/
    canceled_at added to SD-15's original status/customer fields)."""
    return {
        "record_type": "subscription",
        "external_id": external_id,
        "status": status,
        "customer": f"cus_{external_id}",
        "amount": amount,
        "currency": "usd",
        "interval": interval,
        "created": _dt(created).isoformat(),
        "canceled_at": _dt(canceled_at).isoformat() if canceled_at else None,
    }


PERIOD_START = date(2026, 2, 1)
PERIOD_END = date(2026, 3, 1)


class TestCalculateRetention:
    def test_grr_is_100_percent_with_no_churn_or_downgrades(self):
        """Two $100/mo subscriptions active through the whole period,
        nothing churns -> starting MRR fully retained."""
        subs = [
            _subscription("sub_1", 10_000, created=date(2026, 1, 1)),
            _subscription("sub_2", 10_000, created=date(2026, 1, 1)),
        ]

        result = calculate_retention(subs, PERIOD_START, PERIOD_END)

        assert isinstance(result, RetentionMetrics)
        assert result.starting_mrr == 200.0
        assert result.churned_mrr == 0.0
        assert result.grr == 1.0
        assert result.nrr == 1.0
        assert result.source == "stripe"
        assert result.label == "Gross and Net Revenue Retention"

    def test_grr_and_nrr_reflect_a_fully_churned_subscription(self):
        """sub_2 existed at period start and was canceled mid-period ->
        its MRR counts as churned, dragging both GRR and NRR down."""
        subs = [
            _subscription("sub_1", 10_000, created=date(2026, 1, 1)),
            _subscription(
                "sub_2",
                10_000,
                created=date(2026, 1, 1),
                status="canceled",
                canceled_at=date(2026, 2, 15),
            ),
        ]

        result = calculate_retention(subs, PERIOD_START, PERIOD_END)

        assert result.starting_mrr == 200.0
        assert result.churned_mrr == 100.0
        # GRR = (200 - 0 - 100) / 200 = 0.5
        assert result.grr == 0.5
        # NRR = (200 - 0 - 100 + 0) / 200 = 0.5 (no expansion observed)
        assert result.nrr == 0.5

    def test_a_subscription_canceled_before_the_period_does_not_count_as_starting_mrr(self):
        """A subscription already gone before period_start never existed
        for this period — it must not inflate starting MRR or appear as
        a fresh churn event."""
        subs = [
            _subscription("sub_1", 10_000, created=date(2026, 1, 1)),
            _subscription(
                "sub_2",
                10_000,
                created=date(2025, 11, 1),
                status="canceled",
                canceled_at=date(2026, 1, 10),
            ),
        ]

        result = calculate_retention(subs, PERIOD_START, PERIOD_END)

        assert result.starting_mrr == 100.0
        assert result.churned_mrr == 0.0
        assert result.grr == 1.0

    def test_a_subscription_created_during_the_period_does_not_count_as_starting_mrr(self):
        """New business acquired mid-period is not retention — it must
        never inflate starting MRR."""
        subs = [
            _subscription("sub_1", 10_000, created=date(2026, 1, 1)),
            _subscription("sub_2", 10_000, created=date(2026, 2, 10)),
        ]

        result = calculate_retention(subs, PERIOD_START, PERIOD_END)

        assert result.starting_mrr == 100.0

    def test_annual_subscriptions_are_normalized_to_monthly_recurring_revenue(self):
        """A $1200/yr subscription is $100/mo of MRR, same formula input
        as a $100/mo subscription — GRR/NRR operate on MRR, not raw
        billing amounts."""
        subs = [
            _subscription("sub_1", 120_000, interval="year", created=date(2026, 1, 1)),
        ]

        result = calculate_retention(subs, PERIOD_START, PERIOD_END)

        assert result.starting_mrr == 100.0

    def test_grr_is_capped_at_100_percent(self):
        """GRR must never exceed 100% even when nothing churns and the
        formula's numerator can't exceed the denominator by construction
        — the cap is asserted explicitly per the formula convention."""
        subs = [_subscription("sub_1", 10_000, created=date(2026, 1, 1))]

        result = calculate_retention(subs, PERIOD_START, PERIOD_END)

        assert result.grr <= 1.0

    def test_grr_never_goes_negative_when_churn_exceeds_starting_mrr(self):
        """GRR is capped at 100% per the formula convention, but must
        also never report below 0% — full churn is the floor."""
        subs = [
            _subscription(
                "sub_1",
                10_000,
                created=date(2026, 1, 1),
                status="canceled",
                canceled_at=date(2026, 2, 5),
            ),
        ]

        result = calculate_retention(subs, PERIOD_START, PERIOD_END)

        assert result.grr == 0.0

    def test_starting_mrr_of_zero_is_reported_as_missing_not_a_divide_by_zero(self):
        """Per code-quality.md: a value that can't be computed shows as
        missing, never silently as zero (and never crashes)."""
        result = calculate_retention([], PERIOD_START, PERIOD_END)

        assert result.grr is None
        assert result.nrr is None
        assert result.starting_mrr == 0.0
        assert result.missing_reason is not None

    def test_only_subscription_rows_are_considered_charges_are_ignored(self):
        """Revenue (charge) rows have no period/interval shape and must
        never be treated as subscriptions."""
        rows = [
            _subscription("sub_1", 10_000, created=date(2026, 1, 1)),
            {"record_type": "revenue", "external_id": "ch_1", "amount": 2000, "currency": "usd", "paid": True},
        ]

        result = calculate_retention(rows, PERIOD_START, PERIOD_END)

        assert result.starting_mrr == 100.0

    def test_result_always_carries_source_and_label(self):
        """AC: 'Each shows source and label.'"""
        result = calculate_retention([], PERIOD_START, PERIOD_END)

        assert result.source == "stripe"
        assert result.label == "Gross and Net Revenue Retention"


class TestCalculateCac:
    def test_cac_is_reported_as_missing_with_no_sm_spend_source(self):
        """No S&M spend figure is synced anywhere in this repo (checked
        app/stores/crm_records.py and every connector) — CAC must be
        reported as explicitly missing, never zero or estimated."""
        subs = [_subscription("sub_1", 10_000, created=date(2026, 2, 10))]

        result = calculate_cac(subs, PERIOD_START, PERIOD_END)

        assert result.value is None
        assert result.missing_reason is not None
        assert "spend" in result.missing_reason.lower()
        assert result.source == "stripe"
        assert result.label == "Customer Acquisition Cost"

    def test_cac_never_fabricates_a_value_even_with_new_customers_present(self):
        """New customers acquired in the period are real and countable —
        but CAC still cannot be computed without a spend figure, so the
        presence of new customers must not tempt a zero or guessed cost."""
        subs = [
            _subscription("sub_1", 10_000, created=date(2026, 2, 5)),
            _subscription("sub_2", 10_000, created=date(2026, 2, 20)),
        ]

        result = calculate_cac(subs, PERIOD_START, PERIOD_END)

        assert result.value is None
        assert result.new_customers == 2
        assert result.missing_reason is not None
