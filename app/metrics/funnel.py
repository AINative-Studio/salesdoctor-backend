"""SD-29a: As a sales leader, I want funnel conversion rates calculated in
code, so that I see where deals stall.

This module is the calculation engine only — it knows nothing about HTTP
or storage, same separation as app/cleaning/rules.py. It takes a list of
plain deal row dicts (each with a raw `stage_id`) plus a company's stage
map, and returns a per-standard-stage deal count and conversion rate.

Scope (see docs/gap-analysis.md, SD-29 row and Proposed splits, and the
module docstring in tests/test_funnel_conversion.py): the SD-29 issue
bundles three behaviors into one 3pt story. This module implements only
the first, independently valuable slice — stage-conversion rates — per
.ainative/rules/story-sizing.md's "split before starting" rule. Dark-deal
detection and parked/slipped classification are out of scope here.

Stage order is app.cleaning.rules.STANDARD_STAGES — the same normalized
set SD-14's cleaning engine maps raw HubSpot stage ids onto. A deal's raw
`stage_id` is normalized via the company's own stage_map (falling back to
the raw id unchanged when there's no mapping entry, same rule SD-14's
`apply_cleaning_rules` uses) before being counted.

By design (DoD: "No AI arithmetic") every number here is plain,
deterministic Python division — no model call computes or touches these
figures. Per code-quality.md ("a value that couldn't be computed shows as
missing — never silently as zero"), a stage with nothing at the preceding
stage to divide by has `conversion_rate=None`, and the funnel's first
stage (nothing precedes it) always has `conversion_rate=None`.
"""
from __future__ import annotations

from typing import Dict, List

from pydantic import BaseModel

from app.cleaning.rules import STANDARD_STAGES


class StageFunnel(BaseModel):
    """One standard stage's deal count, plus its conversion rate from the
    immediately preceding stage (None for the first stage, or when the
    preceding stage has zero deals to convert from)."""

    stage: str
    deal_count: int
    conversion_rate: float | None


def _normalize_stage(raw_stage_id: str | None, stage_map: Dict[str, str]) -> str:
    """Same fallback rule as app.cleaning.rules.apply_cleaning_rules: a raw
    stage id with no mapping entry is left exactly as-is, never blanked."""
    if raw_stage_id is None:
        return "unknown"
    return stage_map.get(raw_stage_id, raw_stage_id)


def calculate_funnel(deals: List[dict], stage_map: Dict[str, str]) -> List[StageFunnel]:
    """Count deals per standard stage and compute each stage's conversion
    rate from the stage immediately before it, in STANDARD_STAGES order.

    Conversion into stage N is (deals currently at stage N) / (deals
    currently at stage N-1) — a snapshot-based rate over each stage's
    *current* count, since no stage-history-over-time is available from
    the connectors landed so far (see the PR description for why this is
    the right scope for this story, not a shortcut).
    """
    counts: Dict[str, int] = {stage: 0 for stage in STANDARD_STAGES}
    for deal in deals:
        stage = _normalize_stage(deal.get("stage_id"), stage_map)
        if stage in counts:
            counts[stage] += 1

    results: List[StageFunnel] = []
    previous_count: int | None = None
    for stage in STANDARD_STAGES:
        count = counts[stage]
        conversion_rate: float | None = None
        if previous_count is not None and previous_count > 0:
            conversion_rate = count / previous_count
        results.append(StageFunnel(stage=stage, deal_count=count, conversion_rate=conversion_rate))
        previous_count = count

    return results
