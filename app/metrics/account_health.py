"""SD-35: As a CS leader, I want an Account Health watch list, so that I
prepare for calls.

This module is the calculation engine only — it knows nothing about HTTP
or storage, same split-engine-from-storage shape as
app/metrics/churn_risk.py and app/metrics/launch_velocity.py. The router
reads a company's risk reasons (app.metrics.churn_risk, SD-31a), member
roster (app/stores/members.py, SD-05) and setup-progress milestones
(app/stores/setup_progress.py, SD-62/63), then hands all three to this
pure function.

Per the SD-35 issue's own "Code to reuse" note ("Build new. None found.
Directly depends on SD-30/SD-31 landing first") and docs/gap-analysis.md's
SD-35 row ("Account Health list combining SD-31's risk reasons + contacts
+ SD-30's launch milestones + mandatory next-action"): both SD-30 and
SD-31a have since landed on main, so this story composes their already-
shipped outputs rather than computing anything new. "Launch milestones"
reuses SD-62a's own fixed step list/order (app/stores/setup_progress.py's
STEP_ORDER) rather than re-deriving it, the same read-composition shape
SD-62a itself used over SD-63's store.

AC: "A flagged account always has a reason from real data." — this is
read both directions here: an account with zero risk reasons is not
flagged at all (build_watch_list below omits it), and the mandatory
next_action is never fabricated prose — it is a deterministic lookup
keyed on exactly which signal(s) SD-31a's calculate_churn_risk flagged,
so it always traces back to the same real data the reasons list does
(DoD: "No AI arithmetic" — no model call ever decides or writes the next
action).
"""
from __future__ import annotations

from typing import List

from pydantic import BaseModel

from app.metrics.churn_risk import ChurnRisk, RiskReason
from app.stores.setup_progress import STEP_ORDER

#: Deterministic next-action copy, keyed by the exact, sorted set of
#: flagged signal names. Each entry is a fixed lookup, not generated text,
#: so the same combination of flagged signals always yields the same
#: action (DoD: "No AI arithmetic"). New signals (e.g. SD-31b's
#: support-ticket signal) extend this table rather than requiring any
#: free-text input this story has no source for.
_NEXT_ACTION_BY_SIGNALS: dict[tuple[str, ...], str] = {
    ("inactivity",): (
        "Reach out to this account's key contacts to re-engage — no "
        "connector sync activity has been seen recently."
    ),
    ("launch_status",): (
        "Help this account finish guided setup (monitoring step) to get "
        "fully live."
    ),
    ("inactivity", "launch_status"): (
        "Schedule an onboarding check-in: this account has not launched "
        "and has gone quiet — both need attention before the next call."
    ),
}

#: Fallback action for a signal combination not yet in the lookup above
#: (e.g. a future SD-31b signal on its own) — still a fixed, deterministic
#: string, never generated per-account.
_DEFAULT_NEXT_ACTION = (
    "Review this account's flagged risk reasons with the team before the "
    "next call."
)


class Contact(BaseModel):
    """One key contact for an account — this company's own member
    roster (SD-05)."""

    id: str
    email: str
    role: str


class LaunchMilestone(BaseModel):
    """One step of the guided-setup wizard (SD-62/63) and whether this
    account has finished it."""

    step: str
    completed: bool


class AccountHealth(BaseModel):
    """One company's Account Health watch-list entry: why it is at risk,
    its key contacts, its launch milestones, and one mandatory next
    action."""

    account_id: str
    company_id: str
    company_name: str
    risk_score: float
    reasons: List[RiskReason]
    contacts: List[Contact]
    launch_milestones: List[LaunchMilestone]
    next_action: str


class AccountHealthList(BaseModel):
    accounts: List[AccountHealth]


def _next_action_for(reasons: List[RiskReason]) -> str:
    """Deterministic next-action lookup keyed by which signals are
    flagged (sorted so signal order never changes the result). A signal
    reported as missing data (RiskReason.missing=True) still names a real
    gap worth acting on, so it counts toward the key the same as any other
    flagged reason."""
    signals = tuple(sorted(reason.signal for reason in reasons))
    return _NEXT_ACTION_BY_SIGNALS.get(signals, _DEFAULT_NEXT_ACTION)


def _milestones_for(completed_steps: List[str]) -> List[LaunchMilestone]:
    completed = set(completed_steps)
    return [
        LaunchMilestone(step=step, completed=step in completed)
        for step in STEP_ORDER
    ]


def build_account_health(
    account_id: str,
    company_id: str,
    company_name: str,
    churn_risk: ChurnRisk,
    contacts: List[Contact],
    completed_steps: List[str],
) -> AccountHealth:
    """Compose one account's full health entry from the already-computed
    churn-risk score/reasons (SD-31a), this company's member roster
    (SD-05), and its setup-progress milestones (SD-62/63). Always produces
    exactly one next_action (AC: 'mandatory next-action per flagged
    account'), even when there are no reasons at all — the caller (the
    watch-list builder below) is what decides whether an unflagged
    account appears on the list at all.
    """
    return AccountHealth(
        account_id=account_id,
        company_id=company_id,
        company_name=company_name,
        risk_score=churn_risk.risk_score,
        reasons=churn_risk.reasons,
        contacts=contacts,
        launch_milestones=_milestones_for(completed_steps),
        next_action=_next_action_for(churn_risk.reasons),
    )


def is_flagged(churn_risk: ChurnRisk) -> bool:
    """AC: 'A flagged account always has a reason from real data.' An
    account with no risk reasons at all has nothing to watch, so it is
    not flagged — read the other direction, every flagged account has at
    least one real reason behind it, never an empty placeholder."""
    return len(churn_risk.reasons) > 0
