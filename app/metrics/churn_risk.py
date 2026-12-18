"""SD-31a: As a CS leader, I want a churn risk score from inactivity and
launch status, so that silent accounts show up early even before
support-ticket data is connected.

This module is the scoring rule only — it knows nothing about HTTP or
storage, same split-engine-from-storage shape as
app/metrics/enterprise_outliers.py and app/diagnostics/first_read.py. The
router reads a company's sync-run history (app/stores/sync_runs.py,
SD-11/12) and setup progress (app/stores/setup_progress.py, SD-62/63),
then hands both to this pure function.

Per the SD-31 issue's own "Code to reuse" note ("Build new. None found")
and the gap analysis Proposed-splits section: this story bundles 3
independent signals (inactivity, support tickets, launch status), and the
support-ticket signal has no connector until sprint 3. Split into
SD-31a (this module: inactivity + launch status only) and SD-31b
(adds the support-ticket signal on top of this score once a support tool
is connected — tracked separately, not built here).

Signals, both deliberately account-level and anonymized (AC: "Inactivity
uses anonymized account-level scores only" / no individual user data):

- inactivity: days since this company's most recent connector sync run,
  across any tool. A connector sync run carries no per-user data — only
  tool name, timing and a row count — so this reads cleanly as an
  account-level signal. A company with no sync history yet cannot have
  this computed at all; per code-quality.md ("a value that couldn't be
  computed shows as missing — never silently as zero") that is reported
  as a missing-data reason, never silently scored as zero risk.
- launch_status: whether this company has finished the final
  "monitoring" step of the guided setup wizard (SD-62/63) — this
  codebase's own definition of "live". A company that has not finished
  setup is flagged; one that has is not.

By design (DoD: "No AI arithmetic") every score here is plain,
deterministic comparison and addition — no model call ever decides which
accounts are at risk or computes the score.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel

from app.connectors.base import SyncRun
from app.stores.setup_progress import SetupStep

#: A company whose most recent sync is at or past this many days old is
#: flagged inactive. The AC leaves the exact figure unspecified ("silent
#: accounts show up early"); 30 days matches the "silent" framing without
#: being so short that a normal sync cadence false-flags every account.
INACTIVITY_THRESHOLD_DAYS = 30

#: Weight each flagged signal contributes to the overall risk score. Equal
#: weighting between the two signals this split covers — SD-31b adds a
#: third weighted signal (support tickets) on top of this score once a
#: support tool is connected; that rebalancing is SD-31b's job, not this
#: one's.
INACTIVITY_WEIGHT = 0.5
LAUNCH_STATUS_WEIGHT = 0.5


class RiskReason(BaseModel):
    """One signal's contribution to a company's churn-risk score (AC:
    'Each flagged account lists its reasons.'). `missing=True` means this
    signal could not be computed at all (no sync history yet) — reported
    explicitly rather than folded into a fabricated score either way.
    """

    signal: str
    detail: str
    weight: float
    missing: bool = False


class ChurnRisk(BaseModel):
    """A company's current churn-risk score plus the reasons behind it."""

    risk_score: float
    reasons: List[RiskReason]


def _days_since(moment: datetime, now: datetime) -> float:
    delta = now - moment
    return delta.total_seconds() / 86400.0


def _inactivity_reason(sync_runs: List[SyncRun], now: datetime) -> Optional[RiskReason]:
    """Flag inactivity if the most recent sync run (across every tool) is
    at or past the threshold, or if there is no sync history at all — the
    latter reported as missing, not a false "all clear".
    """
    if not sync_runs:
        return RiskReason(
            signal="inactivity",
            detail="No connector sync has ever run for this company — inactivity cannot be computed",
            weight=0.0,
            missing=True,
        )

    most_recent = max(run.ended_at for run in sync_runs)
    days_inactive = _days_since(most_recent, now)

    if days_inactive < INACTIVITY_THRESHOLD_DAYS:
        return None

    return RiskReason(
        signal="inactivity",
        detail=f"No connector sync activity in {int(days_inactive)} days",
        weight=INACTIVITY_WEIGHT,
    )


def _launch_status_reason(completed_steps: List[str]) -> Optional[RiskReason]:
    """Flag launch status if this company has not yet finished the
    guided-setup monitoring step (this codebase's own definition of
    "live")."""
    if SetupStep.MONITORING.value in completed_steps:
        return None

    return RiskReason(
        signal="launch_status",
        detail="Company has not finished guided setup (monitoring step not complete)",
        weight=LAUNCH_STATUS_WEIGHT,
    )


def calculate_churn_risk(
    sync_runs: List[SyncRun],
    completed_steps: List[str],
    now: datetime,
) -> ChurnRisk:
    """Combine the inactivity and launch-status signals into one score
    (AC: 'Risk combines inactivity and launch status.'). Each flagged
    signal's weight is summed into the overall score; a missing-data
    reason contributes nothing (weight 0.0) rather than being guessed
    into either direction.
    """
    reasons: List[RiskReason] = []

    inactivity = _inactivity_reason(sync_runs, now)
    if inactivity is not None:
        reasons.append(inactivity)

    launch_status = _launch_status_reason(completed_steps)
    if launch_status is not None:
        reasons.append(launch_status)

    risk_score = sum(reason.weight for reason in reasons)

    return ChurnRisk(risk_score=risk_score, reasons=reasons)
