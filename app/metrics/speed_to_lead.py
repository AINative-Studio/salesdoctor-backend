"""SD-28: As a sales leader, I want speed to lead against business-hours
SLAs, so that untouched inbound leads stand out.

This module is the calculation engine only — it knows nothing about HTTP
or storage, same split-engine-from-storage shape as app/metrics/funnel.py
and app/metrics/launch_velocity.py. The router hands it plain lead-row
dicts, a per-lead list of candidate "first activity" row dicts, this
company's BusinessHours config, and the current instant.

Decision made by Toby (not Paul), flagged for override if wrong (see this
story's PR description for the full text): no connector synced so far
stores a real CRM-side lead-creation or first-response timestamp. This
module therefore uses two sync-side proxies instead:

- "Lead created" = `_first_synced_at` on the lead's own row in this
  service's crm_records store (app/stores/crm_records.py) — the moment
  this service first saw that row, stamped once on first upsert and never
  rewritten on a later resync.
- "First response" = the earliest `_first_synced_at` among any activity/
  note rows this service has synced for that lead, if any exist.

These are proxies based on *sync* timestamps, not true CRM-side
created/responded timestamps — those aren't synced by any connector yet.
When a lead has no synced activity data at all, this module reports its
response status as "missing", never a fabricated "late" or "on_time".

By design (DoD: "No AI call does any arithmetic") every figure here is
plain, deterministic datetime/zoneinfo math — no model call computes or
classifies these numbers.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from app.stores.business_hours import BusinessHours

#: AC: "Each late lead is counted" — a lead whose first response takes
#: longer than one business hour to arrive is late. No SLA threshold is
#: specified anywhere in the issue or docs, so this uses the smallest
#: whole business-hours unit (1 hour) as the standard "speed to lead"
#: threshold, same way churn_risk.py and launch_velocity.py each state
#: their own threshold constant up front rather than burying it inline.
LATE_THRESHOLD_BUSINESS_HOURS = 1.0


class LeadResponseStatus(BaseModel):
    """One lead's speed-to-lead outcome.

    `response_status` is one of "on_time", "late", or "missing" — never a
    fabricated 0 or a forced on_time/late when there is no synced activity
    to judge a response from.
    """

    external_id: str
    created_at: datetime
    first_response_at: Optional[datetime]
    business_hours_to_respond: Optional[float]
    response_status: str  # "on_time" | "late" | "missing"


class SpeedToLeadResult(BaseModel):
    leads: List[LeadResponseStatus]
    late_count: int
    on_time_count: int
    missing_count: int


def _business_hours_elapsed(
    start: datetime, end: datetime, hours_config: BusinessHours
) -> float:
    """Hours elapsed between `start` and `end`, counting only time that
    falls inside this company's configured work days/hours in its own
    timezone — plain deterministic arithmetic, no AI call involved.

    Both instants are converted into the company's local timezone, then
    walked day by day, clipping each day's contribution to the configured
    [start_hour, end_hour) window and skipping non-work days entirely.
    """
    if end <= start:
        return 0.0

    tz = ZoneInfo(hours_config.timezone)
    local_start = start.astimezone(tz)
    local_end = end.astimezone(tz)

    total_seconds = 0.0
    current_day: date = local_start.date()
    last_day: date = local_end.date()

    while current_day <= last_day:
        if current_day.weekday() in hours_config.work_days:
            day_open = datetime.combine(
                current_day, datetime.min.time(), tzinfo=tz
            ) + timedelta(hours=hours_config.start_hour)
            day_close = datetime.combine(
                current_day, datetime.min.time(), tzinfo=tz
            ) + timedelta(hours=hours_config.end_hour)

            window_start = max(local_start, day_open)
            window_end = min(local_end, day_close)

            if window_end > window_start:
                total_seconds += (window_end - window_start).total_seconds()

        current_day += timedelta(days=1)

    return total_seconds / 3600.0


def calculate_speed_to_lead(
    leads: List[dict],
    first_activity_at_by_lead_id: Dict[str, datetime],
    hours_config: BusinessHours,
) -> SpeedToLeadResult:
    """One company's speed-to-lead outcomes, judged against its own
    business hours.

    `leads` are plain row dicts, each requiring `external_id` and
    `created_at` (the proxy "lead created" timestamp the router resolves
    from crm_records' `_first_synced_at`). `first_activity_at_by_lead_id`
    maps a lead's `external_id` to the proxy "first response" timestamp
    (earliest synced activity/note for that lead) — a lead absent from
    this map has no synced activity data, and is reported as "missing".
    """
    results: List[LeadResponseStatus] = []
    late_count = 0
    on_time_count = 0
    missing_count = 0

    for lead in leads:
        external_id = lead["external_id"]
        created_at = lead["created_at"]
        first_response_at = first_activity_at_by_lead_id.get(external_id)

        if first_response_at is None:
            results.append(
                LeadResponseStatus(
                    external_id=external_id,
                    created_at=created_at,
                    first_response_at=None,
                    business_hours_to_respond=None,
                    response_status="missing",
                )
            )
            missing_count += 1
            continue

        business_hours_to_respond = _business_hours_elapsed(
            created_at, first_response_at, hours_config
        )
        status = (
            "late"
            if business_hours_to_respond > LATE_THRESHOLD_BUSINESS_HOURS
            else "on_time"
        )
        if status == "late":
            late_count += 1
        else:
            on_time_count += 1

        results.append(
            LeadResponseStatus(
                external_id=external_id,
                created_at=created_at,
                first_response_at=first_response_at,
                business_hours_to_respond=business_hours_to_respond,
                response_status=status,
            )
        )

    return SpeedToLeadResult(
        leads=results,
        late_count=late_count,
        on_time_count=on_time_count,
        missing_count=missing_count,
    )
