"""SD-32: As a CEO, I want to split out outlier enterprise deals, so that
averages are honest.

This module is the bucketing rule only — it knows nothing about HTTP or
storage. It takes a list of plain deal-row dicts (the shape
app/stores/crm_records.py stores them in, SD-13) plus a threshold, and
returns the deals split into a "standard" group and an "outliers" group,
each with its own total. Same split-engine-from-storage shape as
app/cleaning/rules.py (SD-14): the router reads a company's saved
threshold and its stored deals, then hands both to this pure function.

"Code to reuse" on the SD-32 issue: "None found. Build new." — no sibling
repo has an outlier-bucketing function to adapt. "Low risk once SD-13
deal-size data exists" — SD-13 (HubSpot connector) is merged and stores
each deal's `amount` in app/stores/crm_records.py, so that data now
exists; this module is what reads it.

By design (DoD: "No AI arithmetic") this is plain, deterministic
comparison and summation — no model call ever decides which deals are
outliers or computes a total.

A deal whose `amount` is missing or not parseable as a number can't be
bucketed by size at all. Per code-quality.md ("a value that couldn't be
computed shows as missing — never silently as zero"), such a deal is
excluded from both groups rather than guessed into the standard bucket as
a fake zero-size deal — the caller gets an explicit excluded count
instead.
"""
from __future__ import annotations

from typing import List

from pydantic import BaseModel


def _parse_amount(raw) -> float | None:
    """HubSpot's own `amount` property arrives as a string (or None) from
    app/connectors/hubspot.py — never assume it is already numeric."""
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


class OutlierSplit(BaseModel):
    """Deals split by size, each group shown beside its own total (AC:
    'The group is shown beside the totals')."""

    threshold: float
    standard: List[dict]
    standard_total: float
    outliers: List[dict]
    outlier_total: float
    excluded_count: int


def split_outliers(deals: List[dict], threshold: float) -> OutlierSplit:
    """Bucket deals at or above `threshold` into the outlier group; the
    rest into the standard group. Each group's total only sums the deals
    it actually holds, so the standard total is never inflated by the
    outliers it excluded (AC: 'averages are honest').
    """
    standard: List[dict] = []
    outliers: List[dict] = []
    standard_total = 0.0
    outlier_total = 0.0
    excluded_count = 0

    for deal in deals:
        amount = _parse_amount(deal.get("amount"))
        if amount is None:
            excluded_count += 1
            continue

        if amount >= threshold:
            outliers.append(deal)
            outlier_total += amount
        else:
            standard.append(deal)
            standard_total += amount

    return OutlierSplit(
        threshold=threshold,
        standard=standard,
        standard_total=standard_total,
        outliers=outliers,
        outlier_total=outlier_total,
        excluded_count=excluded_count,
    )
