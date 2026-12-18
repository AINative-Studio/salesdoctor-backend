"""SD-30: As a CS leader, I want onboarding launch velocity, so that I see
who is slow to launch.

This module is the calculation engine only — it knows nothing about HTTP
or storage, same split-engine-from-storage shape as
app/metrics/churn_risk.py and app/metrics/funnel.py. The router reads a
company's sign-up time (app/stores/companies.py) and monitoring-step
completion time (app/stores/setup_progress.py, SD-62/63), then hands both
to this pure function.

Definition of "launch" (see docs/gap-analysis.md, SD-30 row and the "Needs
from Paul" table, and this module's test file for the full reasoning):
reuses the definition SD-31a already established and shipped for this
codebase — finishing the guided-setup wizard's final "monitoring" step is
"live". No connector's per-task due date is used, since picking one task
out of many as "the" launch moment would be a fabricated business
judgment call, not a read of real data.

By design (DoD: "No AI arithmetic") every number here is plain,
deterministic timedelta math — no model call computes these figures. Per
code-quality.md ("a value that couldn't be computed shows as missing —
never silently as zero"), days_to_launch is None until the company has
actually finished the monitoring step.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel

#: AC: "Accounts past 60 and 90 days are counted."
PAST_DUE_THRESHOLD_DAYS = 60
SEVERELY_PAST_DUE_THRESHOLD_DAYS = 90


class LaunchVelocity(BaseModel):
    """One company's onboarding launch velocity."""

    launched: bool
    days_since_signup: int
    days_to_launch: Optional[int]
    past_60_days: bool
    past_90_days: bool


def _days_between(start: datetime, end: datetime) -> int:
    return int((end - start).total_seconds() // 86400)


def calculate_launch_velocity(
    created_at: datetime,
    monitoring_completed_at: Optional[datetime],
    now: datetime,
) -> LaunchVelocity:
    """Days from sign-up (`created_at`) to launch (`monitoring_completed_at`)
    for one account.

    - `days_to_launch` is only ever set once the company has actually
      launched; before that it is None (missing), never a fabricated 0.
    - `days_since_signup` is always computed — it is what the 60/90-day
      buckets key off of, since an account that signed up 95 days ago and
      still has not launched is exactly the "past 90 days" case the AC
      asks to surface, not a reason to report nothing.
    - The 60/90-day buckets describe days *waiting to launch*: once a
      company has launched, it no longer counts toward either bucket,
      regardless of how long sign-up took.
    """
    days_since_signup = _days_between(created_at, now)
    launched = monitoring_completed_at is not None

    days_to_launch: Optional[int] = None
    if launched:
        days_to_launch = _days_between(created_at, monitoring_completed_at)

    waiting_days = days_since_signup if not launched else 0

    return LaunchVelocity(
        launched=launched,
        days_since_signup=days_since_signup,
        days_to_launch=days_to_launch,
        past_60_days=(not launched) and waiting_days >= PAST_DUE_THRESHOLD_DAYS,
        past_90_days=(not launched) and waiting_days >= SEVERELY_PAST_DUE_THRESHOLD_DAYS,
    )
