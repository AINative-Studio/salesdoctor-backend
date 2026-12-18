"""SD-49: As a founder, I want a First Read diagnostic once my tools
connect, so that I see the biggest leaks right away.

This module is the calculation engine only — it knows nothing about HTTP
or storage, same separation as app/cleaning/rules.py and
app/metrics/funnel.py. It takes a company's already-synced CRM rows
(app/stores/crm_records.py, SD-13) plus its saved cleaning-rules config
(app/stores/cleaning_rules.py, SD-14) and returns the "biggest findings"
— each a plain number computed in code, never an AI judgment call.

Per the gap analysis (docs/gap-analysis.md, SD-49 row): "Build new ...
'Biggest findings' pass over already-synced, already-cleaned data, all
arithmetic in code ... Directly depends on SD-13/14/15 landing first." All
three have landed on main (the HubSpot connector, the cleaning-rules
engine, and the shared connector contract/sync-run log), so this module
only has to read what they already store — no new upstream data model is
needed.

Two findings ship with this story, matching the AC's own examples
verbatim ("such as silent revenue and accounts needing cleanup"):

- `silent_revenue`: the dollar total still sitting in open (non-terminal)
  pipeline stages — deal amounts the company has already won in effort
  but that haven't converted to realized ("won") revenue yet, and so
  don't show up anywhere else as a number. Reuses the same standard-stage
  vocabulary app.cleaning.rules/app.metrics.funnel already normalize onto
  (STANDARD_STAGES) so "won"/"lost" here means exactly what SD-14's
  cleaning engine and SD-29a's funnel already mean by them.
- `accounts_needing_cleanup`: how many of this company's synced rows
  app.cleaning.rules.apply_cleaning_rules would strip as test/sandbox/
  internal noise — i.e. exactly the same count SD-14's own preview
  endpoint would report, run here over the company's real synced rows
  instead of an ad hoc preview payload.

By design (DoD: "No AI arithmetic") every finding here is plain,
deterministic Python — summation and counting, never a model call.
Per code-quality.md ("a value that couldn't be computed shows as missing —
never silently as zero"), a deal whose amount can't be parsed as a number
is excluded from the silent-revenue total rather than guessed in as zero
(same exclusion rule app.metrics.enterprise_outliers already uses for the
same reason).
"""
from __future__ import annotations

from typing import List

from pydantic import BaseModel

from app.cleaning.rules import CleaningRules, STANDARD_STAGES, apply_cleaning_rules

#: Standard stages that mean a deal's revenue has already been realized
#: (won) or will never be (lost) — any other standard stage is still
#: "open" pipeline, counted toward silent revenue.
_TERMINAL_STAGES = {"won", "lost"}


def _parse_amount(raw) -> float | None:
    """Same parsing rule as app.metrics.enterprise_outliers._parse_amount
    — a connector's `amount` field arrives as a string (or missing), never
    assumed to already be numeric."""
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _normalize_stage(raw_stage: str | None, stage_map: dict) -> str:
    """Same fallback rule as app.cleaning.rules.apply_cleaning_rules and
    app.metrics.funnel._normalize_stage: an unmapped raw stage id is left
    exactly as-is, never blanked."""
    if raw_stage is None:
        return "unknown"
    return stage_map.get(raw_stage, raw_stage)


class Finding(BaseModel):
    """One First Read finding: a label, its type, and its number from
    code (AC: 'each with its numbers from code')."""

    type: str
    label: str
    value: float


def compute_silent_revenue(deals: List[dict], stage_map: dict) -> Finding:
    """Dollar total of this company's open (non-terminal-stage) deals —
    revenue already in the pipeline that hasn't converted to a counted,
    realized number yet."""
    total = 0.0
    for deal in deals:
        stage = _normalize_stage(deal.get("stage"), stage_map)
        if stage in _TERMINAL_STAGES:
            continue
        amount = _parse_amount(deal.get("amount"))
        if amount is None:
            continue
        total += amount

    return Finding(
        type="silent_revenue",
        label="Silent revenue sitting in open deals",
        value=total,
    )


def compute_accounts_needing_cleanup(rows: List[dict], rules: CleaningRules) -> Finding:
    """How many of this company's synced rows SD-14's cleaning rules
    would strip as test/sandbox/internal noise — reads the exact same
    rule_counts a PUT/preview round trip on cleaning-rules would report.
    """
    result = apply_cleaning_rules(rows, rules)
    stripped = sum(count.rows_removed for count in result.rule_counts)

    return Finding(
        type="accounts_needing_cleanup",
        label="Accounts needing cleanup",
        value=float(stripped),
    )


def run_first_read(
    deals: List[dict],
    all_rows: List[dict],
    stage_map: dict,
    rules: CleaningRules,
) -> List[Finding]:
    """Run every First Read finding and return them largest first (AC:
    'It lists the largest findings') — plain descending sort by value,
    never an AI-ranked order.
    """
    findings = [
        compute_silent_revenue(deals, stage_map),
        compute_accounts_needing_cleanup(all_rows, rules),
    ]
    findings.sort(key=lambda finding: finding.value, reverse=True)
    return findings


__all__ = [
    "STANDARD_STAGES",
    "Finding",
    "compute_accounts_needing_cleanup",
    "compute_silent_revenue",
    "run_first_read",
]
